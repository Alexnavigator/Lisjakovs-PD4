# -*- coding: utf-8 -*-
"""
Ķekavas novads – WebGIS (PD4). A. Lisjakovs.
Balstīts uz pasniedzēja Streamlit parauga (app.py): SQLite R-tree vektoru indekss, rastru logu ielāde, Folium karte.
Papildināts: slāņu grupas PD1/PD2/PD3/Analīze/OSM, slāņu stili, atribūtu tabula, telpiskās analīzes cilne
(Plotly), NDVI laika slīdnis, interaktīvs telpiskais vaicājums pa teritoriālajām vienībām, automātiska statistika.
Palaišana:  streamlit run app.py
"""
import base64
import io
import json
import math
import re
import sqlite3
import zlib
from pathlib import Path

import folium
import geopandas as gpd
import numpy as np
import pandas as pd
import plotly.express as px
import rasterio
import streamlit as st
from folium.plugins import Fullscreen, MousePosition
from folium.raster_layers import ImageOverlay
from PIL import Image
from rasterio.enums import ColorInterp, Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window, bounds as window_bounds, from_bounds
from shapely.geometry import mapping, shape
from streamlit_folium import st_folium

st.set_page_config(page_title="Ķekavas novads – WebGIS", page_icon="🗺️", layout="wide")

BASE_DIR = Path(__file__).resolve().parent
GEOJSON_DIR = BASE_DIR / "data" / "layers_to_map"
INDEX_DIR = BASE_DIR / "data" / "spatial_index"
RASTER_DIR = BASE_DIR / "data" / "raster_data"
TAB_DIR = BASE_DIR / "data" / "tabulas"
RASTER_EXTS = {".tif", ".tiff"}
CENTER = [56.785, 24.27]

GROUPS = {"PD1": "PD1 – ģeodatubāze (LĢIA, VZD)", "Analize": "Telpiskā analīze (PD4)", "OSM": "OpenStreetMap",
          "PD2": "PD2 – Sentinel-2 NDVI", "PD3": "PD3 – Sentinel-1 izmaiņas"}
NICE = {
    "Petama_teritorija": "Pētāmā teritorija", "Pagasti": "Pagasti", "Pilsetas": "Pilsētas", "Ciemi": "Ciemi",
    "Mezi_LGIA": "Meži (LĢIA)", "Lauksaimniecibas_teritorijas_LGIA": "Lauksaimniecības teritorijas (LĢIA)",
    "Udens_teritorijas_LGIA": "Ūdens teritorijas (LĢIA)", "Apdzivotu_vietu_teritorijas_LGIA": "Apdzīvotu vietu teritorijas (LĢIA)",
    "Ekas_LGIA": "Ēkas (LĢIA)", "Kadastra_grupas_VZD": "Kadastra grupas (VZD)", "Zemes_vienibas_VZD": "Zemes vienības (VZD)",
    "Buves_VZD": "Būves (VZD)", "Buferzonas": "Buferzonas ap apdzīvotām vietām",
    "Apbuve_uz_lauku_meza_zemes": "Dzīvojamā apbūve uz lauku/meža zemes", "Buvju_karstie_punkti": "Būvju karstie punkti (Gi*)",
    "Tuvums_ZV_virs_1km_no_pieturas": "Dzīvojamās ZV > 1 km no pieturas", "Celi": "Ceļi (OSM)", "Objekti": "Sabiedriskie objekti (OSM)",
}
STYLE = {  # krāsa, aizpildījums, līnijas biezums
    "Petama_teritorija": ("#000000", 0.0, 3), "Pagasti": ("#7b3294", 0.0, 2), "Pilsetas": ("#d7191c", 0.05, 2),
    "Ciemi": ("#fdae61", 0.10, 1.5), "Mezi_LGIA": ("#1a9641", 0.55, 0.3), "Lauksaimniecibas_teritorijas_LGIA": ("#f6e05e", 0.55, 0.3),
    "Udens_teritorijas_LGIA": ("#2b83ba", 0.65, 0.3), "Apdzivotu_vietu_teritorijas_LGIA": ("#e7a99c", 0.6, 0.3),
    "Ekas_LGIA": ("#8c510a", 0.8, 0.5), "Kadastra_grupas_VZD": ("#5e3c99", 0.0, 1.5), "Zemes_vienibas_VZD": ("#555555", 0.05, 0.6),
    "Buves_VZD": ("#a6611a", 0.7, 0.5), "Apbuve_uz_lauku_meza_zemes": ("#e31a1c", 0.6, 0.6),
    "Tuvums_ZV_virs_1km_no_pieturas": ("#ff00ff", 0.9, 1), "Celi": ("#ff7f00", 0.0, 2), "Objekti": ("#0571b0", 0.9, 1),
}
ZONE_COL = {"pilsetas un ciemi": "#d7191c", "pilsētas un ciemi": "#d7191c", "0–500 m": "#fc8d59",
            "500–1000 m": "#fee08b", "1000–2000 m": "#d9ef8b", "> 2000 m": "#91cf60"}
GI_COL = {3: "#b2182b", 2: "#ef8a62", 1: "#fddbc7", 0: "#f7f7f7", -1: "#d1e5f0", -2: "#67a9cf", -3: "#2166ac"}
FIX = {"Lauksaimnieciba": "Lauksaimniecība", "Mezi": "Meži", "Udeni": "Ūdeņi", "Apbuve": "Apbūve",
       "pilsetas un ciemi": "pilsētas un ciemi", "Balozi": "Baloži", "Kekava": "Ķekava", "Kekavas pag.": "Ķekavas pag."}


# ================================================== SQLITE R-TREE (pasniedzēja parauga funkcijas)
def _open_readonly_db(p):
    return sqlite3.connect(f"{Path(p).resolve().as_uri()}?mode=ro", uri=True)


@st.cache_data
def get_layer_meta(p):
    c = _open_readonly_db(p)
    try:
        rows = dict(c.execute("SELECT key, value FROM meta").fetchall())
    finally:
        c.close()
    return {"name": rows.get("name", Path(p).stem), "feature_count": int(rows.get("feature_count", "0")),
            "fields": json.loads(rows.get("fields", "[]")), "bounds": json.loads(rows.get("bounds", "null")),
            "has_rtree": rows.get("has_rtree", "0") == "1"}


def _simplify_tolerance_for_zoom(z):
    return 0.0 if z >= 16 else 0.00003 if z >= 14 else 0.00015 if z >= 12 else 0.0006 if z >= 10 else 0.002


@st.cache_data(max_entries=80, show_spinner=False)
def query_viewport_geojson(p, bbox, max_features, simplify_tol, tooltip_fields):
    meta = get_layer_meta(p)
    c = _open_readonly_db(p)
    try:
        cur = c.cursor()
        if bbox is None:
            total = meta["feature_count"]
            rows = cur.execute("SELECT payload FROM features LIMIT ?", (max_features,)).fetchall()
        else:
            minx, miny, maxx, maxy = bbox
            total = cur.execute("SELECT COUNT(*) FROM features_rtree WHERE maxx>=? AND minx<=? AND maxy>=? AND miny<=?",
                                (minx, maxx, miny, maxy)).fetchone()[0]
            rows = cur.execute("SELECT f.payload FROM features_rtree r JOIN features f ON f.id=r.id "
                               "WHERE r.maxx>=? AND r.minx<=? AND r.maxy>=? AND r.miny<=? LIMIT ?",
                               (minx, maxx, miny, maxy, max_features)).fetchall()
    finally:
        c.close()
    feats = []
    for (blob,) in rows:
        f = json.loads(zlib.decompress(blob).decode("utf-8"))
        if tooltip_fields:
            pr = f.get("properties") or {}
            f["properties"] = {k: str(pr.get(k, "")) for k in tooltip_fields}
        if simplify_tol > 0 and f.get("geometry") and f["geometry"]["type"] not in ("Point", "MultiPoint"):
            try:
                g = shape(f["geometry"]).simplify(simplify_tol, preserve_topology=True)
                if not g.is_empty:
                    f["geometry"] = mapping(g)
            except Exception:
                pass
        feats.append(f)
    return {"type": "FeatureCollection", "features": feats}, len(feats), total


# ================================================== RASTRI (pasniedzēja parauga loģika, saīsināta)
def _read_window_rgba(ds, viewport_bbox, max_dimension, pad=0.2):
    full = Window(0, 0, ds.width, ds.height)
    b = ds.bounds
    if viewport_bbox is not None:
        vminx, vminy, vmaxx, vmaxy = viewport_bbox
        px_, py_ = (vmaxx - vminx) * pad, (vmaxy - vminy) * pad
        l, bo, r, t = max(b.left, vminx - px_), max(b.bottom, vminy - py_), min(b.right, vmaxx + px_), min(b.top, vmaxy + py_)
        if l >= r or bo >= t:
            return None, None
        win = from_bounds(l, bo, r, t, transform=ds.transform).round_offsets().round_lengths().intersection(full)
    else:
        win = full
    sc = max(win.width / max_dimension, win.height / max_dimension, 1.0)
    ow, oh = max(1, int(round(win.width / sc))), max(1, int(round(win.height / sc)))
    n = 4 if ds.count >= 4 else ds.count
    arr = ds.read(list(range(1, n + 1)), window=win, out_shape=(n, oh, ow), resampling=Resampling.nearest)
    if n >= 4:
        rgba = np.moveaxis(arr[:4], 0, -1).astype(np.uint8)
    else:
        rgb = np.moveaxis(arr[:3] if n >= 3 else np.repeat(arr[:1], 3, 0), 0, -1).astype(np.uint8)
        rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    l, bo, r, t = window_bounds(win, ds.transform)
    return rgba, {"left": l, "bottom": bo, "right": r, "top": t}


@st.cache_data(max_entries=30, show_spinner=False)
def load_raster_viewport(path, bbox, max_dimension=2000):
    with rasterio.open(path) as src:
        if src.crs is not None and src.crs.to_epsg() == 4326:
            rgba, cb = _read_window_rgba(src, bbox, max_dimension)
        else:
            with WarpedVRT(src, crs="EPSG:4326", resampling=Resampling.nearest) as vrt:
                rgba, cb = _read_window_rgba(vrt, bbox, max_dimension)
    if rgba is None:
        return None, None
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgba), mode="RGBA").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), cb


# ================================================== palīgfunkcijas
def split_name(stem):
    g, _, n = stem.partition("__")
    return g, n


def nice(stem):
    g, n = split_name(stem)
    return NICE.get(n, n.replace("_", " "))


def style_fn(stem):
    _, n = split_name(stem)
    col, fo, w = STYLE.get(n, ("#3388ff", 0.3, 1.5))
    if n == "Buferzonas":
        return lambda f: {"color": "#444", "weight": 0.8, "fillColor": ZONE_COL.get(f["properties"].get("ZONA", ""), "#ccc"),
                          "fillOpacity": 0.45}
    if n == "Buvju_karstie_punkti":
        return lambda f: {"color": "#999", "weight": 0.2, "fillOpacity": 0.65,
                          "fillColor": GI_COL.get(int(float(f["properties"].get("Gi_Bin", 0) or 0)), "#fff")}
    return lambda f, col=col, fo=fo, w=w: {"color": col, "fillColor": col, "weight": w, "fillOpacity": fo}


@st.cache_data
def load_gdf(stem):
    return gpd.read_file(GEOJSON_DIR / f"{stem}.geojson")


@st.cache_resource
def load_3059(stem):
    return load_gdf(stem).to_crs(3059)


@st.cache_data
def tab(name):
    p = TAB_DIR / f"{name}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p)
    return df.replace(FIX)


def zoom_for_bounds(minx, miny, maxx, maxy):
    span = max(maxx - minx, maxy - miny, 0.0005)
    return max(3, min(18, int(math.floor(math.log2(360.0 / span))) + 1))


def extract_bbox(ms):
    if not isinstance(ms, dict) or not isinstance(ms.get("bounds"), dict):
        return None
    sw, ne = ms["bounds"].get("_southWest"), ms["bounds"].get("_northEast")
    if not sw or not ne:
        return None
    return (round(sw["lng"], 5), round(sw["lat"], 5), round(ne["lng"], 5), round(ne["lat"], 5))


# ================================================== stāvoklis
ss = st.session_state
ss.setdefault("view_center", CENTER)
ss.setdefault("view_zoom", 11)
ss.setdefault("loaded_bounds", None)
ss.setdefault("map_version", 0)

index_files = sorted(INDEX_DIR.glob("*.sqlite")) if INDEX_DIR.exists() else []
stems = [f.stem for f in index_files]
raster_files = sorted(p for p in RASTER_DIR.rglob("*") if p.suffix.lower() in RASTER_EXTS) if RASTER_DIR.exists() else []

# ================================================== virsraksts
st.title("🗺️ Ķekavas novads – WebGIS")
st.caption("Studiju projekts kursā *Kartogrāfija un fotogrammetrija* · A. Lisjakovs · "
           "Problēmsituācija: piepilsētas apbūves izplešanās ietekme uz lauksaimniecības un meža zemēm")

# ================================================== sānu izvēlne
st.sidebar.header("Slāņi")
defaults = {"PD1__Petama_teritorija", "PD1__Pagasti", "PD1__Pilsetas", "PD1__Ciemi"}
selected = []
for g, gname in GROUPS.items():
    gst = [s for s in stems if split_name(s)[0] == g]
    if not gst:
        continue
    with st.sidebar.expander(gname, expanded=(g in ("PD1", "Analize"))):
        for s in gst:
            if st.checkbox(nice(s), value=(s in defaults), key=f"cb_{s}"):
                selected.append(s)

ndvi = sorted([p for p in raster_files if re.search(r"(?<!d)NDVI_\d{8}$", p.stem)], key=lambda p: p.stem)  # bez ΔNDVI
other_r = [p for p in raster_files if p not in ndvi]
sel_rasters = []
st.sidebar.header("Rastri (PD2, PD3)")
if ndvi:
    if st.sidebar.checkbox("NDVI laika slīdnis (Sentinel-2)", value=False):
        dates = [re.search(r"(\d{8})", p.stem).group(1) for p in ndvi]
        d = st.sidebar.select_slider("NDVI datums", options=dates, value=dates[len(dates) // 2],
                                     format_func=lambda x: f"{x[6:]}.{x[4:6]}.{x[:4]}")
        sel_rasters.append(ndvi[dates.index(d)])
for p in other_r:
    if st.sidebar.checkbox(p.stem.replace("_", " "), value=False, key=f"r_{p.stem}"):
        sel_rasters.append(p)
if not raster_files:
    st.sidebar.info("PD2/PD3 rastri vēl nav sagatavoti – palaist `pd4_datu_konvertesana` pēc PD2/PD3 izpildes.")
raster_opacity = st.sidebar.slider("Rastru caurspīdīgums", 0.0, 1.0, 0.75, 0.05)

st.sidebar.header("Iestatījumi")
max_features = st.sidebar.slider("Maks. objekti slānī skatā", 500, 15000, 5000, 500)
enable_tooltips = st.sidebar.checkbox("Atribūtu uznirstošie logi", value=True)
zoom_novads = st.sidebar.button("Tuvināt novadam", width="stretch")

# ================================================== cilnes
t_map, t_attr, t_an, t_q, t_about = st.tabs(["🗺️ Karte", "📋 Atribūti", "📊 Telpiskā analīze",
                                             "🔎 Telpiskais vaicājums", "ℹ️ Par projektu"])

with t_map:
    map_key = f"gis_map_{ss.map_version}"
    ms = ss.get(map_key)
    cb = extract_bbox(ms)
    if zoom_novads:
        ss.view_center, ss.view_zoom, ss.loaded_bounds = CENTER, 11, None
        ss.map_version += 1
    elif cb is not None:
        ss.loaded_bounds = cb
        ss.view_zoom = int(round(ms.get("zoom", ss.view_zoom)))
        ss.view_center = [ms["center"]["lat"], ms["center"]["lng"]]

    m = folium.Map(location=ss.view_center, zoom_start=ss.view_zoom, tiles=None, prefer_canvas=True)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri World Imagery", name="Esri World Imagery").add_to(m)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", show=False).add_to(m)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri World Topo Map", name="Esri World Topo Map", show=False).add_to(m)
    Fullscreen().add_to(m)
    MousePosition(position="bottomright").add_to(m)

    for p in sel_rasters:
        uri, crop = load_raster_viewport(str(p), ss.loaded_bounds, 2200)
        if uri:
            fg = folium.FeatureGroup(name=f"Rastrs: {p.stem}")
            ImageOverlay(uri, bounds=[[crop["bottom"], crop["left"]], [crop["top"], crop["right"]]],
                         opacity=raster_opacity, zindex=10).add_to(fg)
            fg.add_to(m)

    tol = _simplify_tolerance_for_zoom(ss.view_zoom)
    status = []
    order = sorted(selected, key=lambda s: (STYLE.get(split_name(s)[1], ("", 0.3, 1))[1] == 0.0, s))  # poligoni apakšā
    for s in order:
        db = INDEX_DIR / f"{s}.sqlite"
        meta = get_layer_meta(str(db))
        tf = tuple(meta["fields"][:8]) if enable_tooltips else ()
        gj, shown, total = query_viewport_geojson(str(db), ss.loaded_bounds, max_features, tol, tf)
        fg = folium.FeatureGroup(name=nice(s))
        if shown:
            is_pt = gj["features"] and gj["features"][0]["geometry"]["type"] in ("Point", "MultiPoint")
            folium.GeoJson(gj, style_function=style_fn(s),
                           marker=folium.CircleMarker(radius=4, fill=True) if is_pt else None,
                           tooltip=folium.GeoJsonTooltip(fields=list(tf), sticky=True) if tf else None).add_to(fg)
        fg.add_to(m)
        status.append(f"**{nice(s)}**: {shown:,} no {total:,} skatā (kopā {meta['feature_count']:,})")
    folium.LayerControl(collapsed=False).add_to(m)
    st_folium(m, height=720, use_container_width=True, returned_objects=["bounds", "zoom", "center"], key=map_key)
    with st.expander("Slāņu statuss"):
        for line in status:
            st.markdown(line)
    if "Analize__Buferzonas" in selected:
        st.markdown(" ".join(f"<span style='background:{c};padding:2px 8px'>{z}</span>" for z, c in ZONE_COL.items()
                             if z != "pilsetas un ciemi"), unsafe_allow_html=True)
    if "Analize__Buvju_karstie_punkti" in selected:
        st.markdown("Gi*: " + " ".join(f"<span style='background:{c};padding:2px 8px'>{k:+d}</span>"
                                        for k, c in GI_COL.items()) + " (+3 = karstais punkts 99 %)", unsafe_allow_html=True)

with t_attr:
    if not stems:
        st.warning("Nav datu.")
    else:
        lay = st.selectbox("Slānis", stems, format_func=nice,
                           index=stems.index("PD1__Zemes_vienibas_VZD") if "PD1__Zemes_vienibas_VZD" in stems else 0)
        g = load_gdf(lay)
        df = pd.DataFrame(g.drop(columns="geometry"))
        q = st.text_input("Filtrs (teksts jebkurā kolonnā)")
        if q:
            df = df[df.astype(str).apply(lambda r: r.str.contains(q, case=False, na=False)).any(axis=1)]
        st.write(f"{len(df):,} ieraksti · CRS: WGS84 (EPSG:4326) · ģeometrija: {', '.join(g.geom_type.unique())}")
        st.dataframe(df, width="stretch", height=520)
        st.download_button("Lejupielādēt CSV", df.to_csv(index=False).encode("utf-8-sig"), f"{lay}.csv")

with t_an:
    st.subheader("1. Buferzonu un pārklāšanās analīze – zemes lietojums ap apdzīvotām vietām")
    z = tab("Tab_zonas_lietojums")
    if z is not None:
        order_z = ["pilsētas un ciemi", "0–500 m", "500–1000 m", "1000–2000 m", "> 2000 m"]
        fig = px.bar(z, x="ZONA", y="PERCENTAGE", color="LIETOJUMS", category_orders={"ZONA": order_z},
                     color_discrete_map={"Meži": "#1a9641", "Lauksaimniecība": "#f6e05e", "Ūdeņi": "#2b83ba", "Apbūve": "#d7191c"},
                     labels={"PERCENTAGE": "% no zonas platības", "ZONA": "Zona", "LIETOJUMS": "LĢIA zemes lietojums"})
        st.plotly_chart(fig, width="stretch")
        st.caption("Pilsētu un ciemu robežās lauksaimniecības zeme aizņem ~60 %, apbūve ~14 %; tālāk par 2 km – meži ~82 %.")
    st.subheader("2. Dzīvojamās apbūves zemes vienības (VZD) uz LĢIA lauksaimniecības / meža zemes")
    a = tab("Tab_apbuve_lauku_meza_pa_vienibam")
    if a is not None:
        c1, c2 = st.columns([3, 2])
        c1.plotly_chart(px.bar(a, x="NOSAUKUMS", y="AREA", color="LIETOJUMS",
                               color_discrete_map={"Meži": "#1a9641", "Lauksaimniecība": "#e6c229"},
                               labels={"AREA": "ha", "NOSAUKUMS": "Teritoriālā vienība"}), width="stretch")
        piv = a.pivot_table(index="NOSAUKUMS", columns="LIETOJUMS", values="AREA", aggfunc="sum").round(1)
        piv["Kopā, ha"] = piv.sum(axis=1)
        c2.dataframe(piv.sort_values("Kopā, ha", ascending=False), width="stretch")
        st.caption("Dzīvojamās apbūves zemes vienības, kas pēc LĢIA Topo50 atrodas uz lauksaimniecības vai meža zemes, "
                   "rāda teritorijas, kur notiek (vai plānota) zemes lietojuma maiņa. Lielākā platība – Ķekavas pagastā.")
    st.subheader("3. Karsto punktu analīze (Getis-Ord Gi*) – būvju blīvums 500 m šūnās")
    h = tab("karsto_punktu_kopsavilkums")
    if h is not None:
        st.plotly_chart(px.bar(h, x="klase", y="šūnas", text="būves", labels={"klase": "Gi* klase", "šūnas": "šūnu skaits"}),
                        width="stretch")
        st.caption("Statistiski nozīmīgi karstie punkti (99 %) koncentrējas Baložos, Ķekavā, Katlakalnā, Rāmavā un Baldonē.")
    st.subheader("4. Tuvuma analīze – dzīvojamās zemes vienības un OSM pieturas / skolas")
    p = tab("tuvuma_analize_pa_vienibam")
    if p is not None:
        st.dataframe(p.rename(columns={"NOSAUKUMS": "Vienība", "zemes_vienibas": "Dzīv. ZV", "pietura_med_m": "Pietura, mediāna m",
                                       "pietura_virs_1km_pct": "> 1 km no pieturas, %", "skola_med_m": "Skola/bērnudārzs, mediāna m",
                                       "skola_virs_3km_pct": "> 3 km no skolas, %"}), width="stretch")

with t_q:
    st.subheader("Interaktīvs telpiskais vaicājums: statistika izvēlētajai teritoriālajai vienībai")
    if "PD1__Pagasti" in stems and "PD1__Pilsetas" in stems:
        pg = load_3059("PD1__Pagasti")
        pl = load_3059("PD1__Pilsetas")
        pg = gpd.overlay(pg, pl[["geometry"]], how="difference")
        units = pd.concat([pg, pl])[["NOSAUKUMS", "geometry"]].reset_index(drop=True)
        u = st.selectbox("Teritoriālā vienība", units["NOSAUKUMS"].tolist())
        geom = units.loc[units["NOSAUKUMS"] == u, "geometry"].iloc[0]
        rows = [{"Rādītājs": "Platība, km²", "Vērtība": round(geom.area / 1e6, 2)}]
        for s, lab in [("PD1__Mezi_LGIA", "Meži, km²"), ("PD1__Lauksaimniecibas_teritorijas_LGIA", "Lauksaimniecība, km²"),
                       ("PD1__Udens_teritorijas_LGIA", "Ūdeņi, km²"), ("PD1__Apdzivotu_vietu_teritorijas_LGIA", "Apbūve (LĢIA), km²")]:
            if s in stems:
                gg = load_3059(s)
                rows.append({"Rādītājs": lab, "Vērtība": round(gg.intersection(geom).area.sum() / 1e6, 2)})
        for s, lab in [("PD1__Zemes_vienibas_VZD", "Zemes vienības, skaits"), ("PD1__Buves_VZD", "Būves (VZD), skaits"),
                       ("OSM__Objekti", "OSM sabiedriskie objekti, skaits")]:
            if s in stems:
                gg = load_3059(s)
                rows.append({"Rādītājs": lab, "Vērtība": int(gg.representative_point().within(geom).sum())})
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        if "PD1__Zemes_vienibas_VZD" in stems:
            zv = load_3059("PD1__Zemes_vienibas_VZD")
            zv = zv[zv.representative_point().within(geom)]
            top = zv["LietMerkis"].fillna("nav datu").str.slice(0, 70).value_counts().head(8).reset_index()
            top.columns = ["Lietošanas mērķis", "ZV skaits"]
            st.plotly_chart(px.bar(top, x="ZV skaits", y="Lietošanas mērķis", orientation="h"), width="stretch")
    else:
        st.info("Nav administratīvo slāņu.")

with t_about:
    st.markdown("""
**Pētāmā teritorija:** Ķekavas novads (443,9 km²) – pilsētas Ķekava, Baloži, Baldone; Ķekavas, Daugmales, Baldones pagasts; 22 ciemi.

**Datu avoti:**
- LĢIA Topogrāfiskā karte 1:50 000, 2. izdevums (meži, lauksaimniecība, ūdeņi, apbūve, ēkas);
- VZD Valsts adrešu reģistrs – administratīvās teritorijas un teritoriālās vienības;
- VZD Kadastra informācijas sistēmas atvērtie telpiskie un teksta dati (zemes vienības, būves, kadastra grupas);
- OpenStreetMap (© OSM līdzautori, ODbL) – ceļi, pieturas, skolas, veikali;
- Copernicus Sentinel-2 L2A (NDVI, PD2) un Sentinel-1 GRD (Log Ratio, REACTIV, PD3) – © ESA/Copernicus;
- Esri World Imagery fonkarte.

**Datu sagatavošana:** ArcGIS Pro ģeodatubāze (PD1, LKS-92 TM) → GeoPackage + GeoJSON (WGS84) → SQLite R-tree indekss;
rastri → WGS84 RGBA GeoTIFF (notebook `PD4_datu_konvertesana.ipynb`). Telpiskā analīze – ArcGIS Pro (arcpy) un GeoPandas.
""")
