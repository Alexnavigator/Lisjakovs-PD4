# Ķekavas novads – WebGIS (Praktiskais darbs Nr. 4)

Autors: A. Lisjakovs · Studiju kurss „Kartogrāfija un fotogrammetrija”

Interaktīva Streamlit ģeotelpiskā lietotne, kas apvieno studiju projekta praktisko darbu rezultātus Ķekavas novadam:

| Avots | Slāņi |
|---|---|
| PD1 – vektordati (LĢIA, VZD) | pētāmā teritorija, pagasti, pilsētas, ciemi, meži, lauksaimniecības, ūdens un apdzīvotu vietu teritorijas, ēkas, būves, zemes vienības, kadastra grupas |
| PD2 – Sentinel-2 | NDVI 12 datumiem (2025. g. marts–oktobris, laika slīdnis), 3 ΔNDVI kartes |
| PD3 – Sentinel-1 | Log Ratio (VH, VV, 07.04 → 10.09.2025), REACTIV (VH, VV) |
| OpenStreetMap | ceļi, objekti (pieturas, skolas u. c.) |
| Telpiskā analīze | buferzonas, apbūve uz lauku/meža zemes, tuvuma analīze, būvju karsto punktu analīze |

## Funkcijas
- **Karte** – slāņu ieslēgšana/izslēgšana sānu izvēlnē, Esri pamatkartes, NDVI laika slīdnis, uznirstošie atribūti.
- **Atribūti** – jebkura slāņa atribūtu tabula, teksta filtrs, CSV lejupielāde.
- **Telpiskā analīze** – rezultātu kartes un statistikas grafiki (Plotly).
- **Telpiskais vaicājums** – statistika izvēlētajam pagastam vai pilsētai (zemes segums, zemes vienības, būves, OSM objekti); kartes skatā objekti tiek atlasīti ar SQLite R-tree telpisko indeksu.
- **Par projektu** – datu avoti un metodika.

## Palaišana lokāli
```bash
pip install -r requirements.txt
streamlit run app.py
```
Ieteicamā Python versija: 3.12.

## Dati
Visi dati ir `data/` mapē: `layers_to_map/` (GeoJSON, WGS84), `spatial_index/` (SQLite R-tree), `raster_data/`
(GeoTIFF, saspiesti), `tabulas/` (CSV). Dati sagatavoti ar Jupyter Notebook `PD4_datu_konvertesana.ipynb`.

Datu avoti: Latvijas Ģeotelpiskās informācijas aģentūra (Topo50), Valsts zemes dienests (kadastra atvērtie dati),
Copernicus Sentinel-1/2 (© ESA, 2025, apstrādāts ar ESA SNAP), © OpenStreetMap līdzautori (ODbL), Esri pamatkartes.
