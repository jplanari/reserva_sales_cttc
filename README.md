# Reserves de sales (versió sense login UPC)

Sistema de reserves de sales per a un grup de recerca. Aquesta branca no requereix identificació: cada reserva porta el nom de qui la fa, i qualsevol persona de la xarxa pot editar o cancel·lar reserves.

- `server.py`: servidor (biblioteca estàndard de Python 3.8+).
- `index.html`: gestió de reserves.
- `vista.html`: pantalla de disponibilitat (`/vista` i `/vista?sala=ID`), sense noms.

## Execució

```bash
python3 server.py                 # http://0.0.0.0:8080
PORT=9000 python3 server.py
```

Les dades es guarden a `reserves-data.json`, que no es versiona.

**Atenció:** sense autenticació, qualsevol persona amb accés a la xarxa pot modificar les dades. Cal limitar l'accés al servidor des de la xarxa.
