# Reserves de sales

Sistema de reserves de sales per a un grup de recerca.

- `server.py`: servidor (biblioteca estàndard de Python 3.8+). Gestió amb login UPC (CAS) i pantalla de disponibilitat sense login.
- `index.html`: gestió de reserves (requereix sessió).
- `vista.html`: pantalla de disponibilitat (`/vista` i `/vista?sala=ID`).

## Execució

```bash
PUBLIC_URL=http://IP_DEL_SERVIDOR:8080 python3 server.py
```

`PUBLIC_URL` ha de coincidir amb la URL registrada al CAS de la UPC. Les dades es guarden a `reserves-data.json`, que no es versiona.
