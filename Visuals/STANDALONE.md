# Standalone dashboard (first milestone)

Keep the existing notebooks and data. From Visuals in the same Python environment
used for notebook 06:
```powershell
py -m pip install -r requirements.txt
py -m streamlit run vht_app.py
```
Use the exact Python executable from your notebook kernel if it differs from py.
The default database is ../database/data/lakehouse_pilot. Set VHT_LAKEHOUSE_ROOT
to change that path. Refresh publications clears the read cache. No data is
downloaded, published or trained by the application.

The 3D checkbox filters declared assets, not verified local assets. Selected
assets are verified before rendering. Predictions retain their original
restrictions. Notebook 06 remains a working fallback.

Next: verify the application with your existing data; then add dated clinical
events and anatomical navigation. The data-source protocol is a first boundary,
not yet a tested integration with the other group's platform.
