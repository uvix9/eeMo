# Two of Us photo booth prototype

Run the app from this folder so the two-device room flow can use the room server:

```sh
python3 server.py
```

Then open `http://localhost:8000/` on the computer running the server. For another device on the same Wi-Fi, open `http://<this-computer's-LAN-IP>:8000/` there.

The server creates six-character room codes (three digits followed by three letters), assigns each room two players, reserves yellow or blue for the first player who chooses it, and relays ready states, cursor positions, and shared frame choices. Both players need to choose the same strip before the booth opens. After both photo strips are complete, each player can approve the photos or request a retake; both must approve to enter the shared decoration page, where sticker placements sync across the room. Room data is held in memory and is cleared when the server stops; this prototype needs persistent storage and a hosted server for use outside a local network.


Photo booth note: Captured images are kept in server memory for the active room and served to both players. They are cleared when the server restarts or the room is retaken; this prototype does not permanently store or export photos yet. Camera access is requested after a player clicks the record control and works on localhost or an HTTPS site.


## Deploy on Render

This repository includes a `render.yaml` Blueprint for a Python web service. Push the repository to GitHub, then in Render choose **New → Blueprint**, connect the repository, and deploy the `eemo-photo-booth` service. Render provides an HTTPS URL, which browsers require for camera access outside localhost.

The app uses one in-memory server process for room codes, shared photo review, and sticker placements. Keep one instance; room data and photos are cleared whenever the service restarts. Render free web services can spin down after 15 minutes without inbound traffic, so the first visit after idle may take about a minute to wake.
