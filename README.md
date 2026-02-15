# Offload Pi – Raspberry Pi 4 adat-offload SMB megosztásra (webes felülettel)

Ez a projekt egy Raspberry Pi 4-es eszközt “adat másoló” / offload állomássá alakít:

- USB-n csatlakoztatott SSD (forrás) fájljainak másolása SMB megosztásra (NAS)
- Egyszerű, modern webes kezelőfelület (mobil + desktop)
- SMB beállítások a GUI-ból (megosztás, felhasználó, jelszó, két IP: LAN + Tailscale)
- Tailscale státusz kijelzés (Tailscale IP, elérhetőség)
- Másolás háttérben fut (nem kell nyitva tartani a böngészőt)
- Folyamat megszakítás gomb (megerősítéssel)
- Discord webhook értesítések 25/50/75/100%-nál (átlagsebesség + ETA)
- Speedtest (speedtest.net szerverek) külön menüpontban
- Másolási idő kalkulátor (kiválasztott méret + feltöltési sebesség alapján)
- Régebbi folyamatok (History)

> **Fontos:** SMB megosztást a program CIFS mount-on keresztül kezeli, ezért a szolgáltatás alapértelmezetten root-ként fut (hogy tudjon mountolni). Ha szeretnéd “hardening”-elni, a README végén találsz javaslatokat.

---

## Gyors telepítés (Raspberry Pi OS / Debian alapú)

### 1) Előkészületek
```bash
sudo apt update
sudo apt install -y git
```

### 2) Repo klónozása
```bash
sudo mkdir -p /opt
cd /opt
sudo git clone <A_SAJÁT_GITHUB_REPÓD_URL-JE> offload-pi
cd /opt/offload-pi
```

### 3) Telepítés (systemd service + venv + szükséges csomagok)
```bash
sudo bash ./scripts/install.sh
```

### 4) Tailscale (ha használod)
A telepítő próbálja felrakni a Tailscale-t, de a beléptetéshez neked kell futtatni:
```bash
sudo tailscale up
```

### 5) Elérés “saját domain”-nel: `offload.local`
A `.local` név mDNS/Avahi alapján működik.

- Állíts be hostnevet:
```bash
sudo hostnamectl set-hostname offload
```

- Indítsd újra az Avahi-t (általában már fut):
```bash
sudo systemctl restart avahi-daemon
```

Ezután LAN-on elérhető lesz:
- `http://offload.local:8080`

Tailscale-en pedig a Pi Tailscale IP-jével:
- `http://<PI_TAILSCALE_IP>:8080`

---

## Használat

1. Csatlakoztasd az SSD-t USB-n (a Pi automatikusan mountolja tipikusan `/media/...` alá).
2. Nyisd meg a web UI-t.
3. **Settings** menüben add meg:
   - NAS LAN IP + NAS Tailscale IP
   - SMB share neve
   - felhasználó / jelszó
   - alapértelmezett cél mappa (share-en belül)
   - opcionálisan Discord webhook
4. **Home**:
   - válaszd ki a forrás meghajtót
   - futtasd a meghajtó indexelést (Scan)
   - jelöld ki a fájlokat vagy válaszd a “minden ilyen típus” opciót
   - válaszd ki a cél mappát a share-en belül
   - indítsd a másolást (megerősítéssel)
5. **History**: korábbi futások
6. **Speedtest**: ellenőrzés másolás előtt (külön oldalon)

---

## Konfig és állapotfájlok

A kód frissítésekor **nem vesznek el**:

- Config: `/etc/offload/config.yaml`
- DB: `/var/lib/offload/offload.db`
- SMB credential file: `/etc/offload/smb.credentials` (600 jogosultság)
- SMB mount point: `/mnt/offload_smb`

---

## Frissítés (Git pull)

```bash
cd /opt/offload-pi
sudo git pull
sudo bash ./scripts/update.sh
```

---

## Biztonsági megjegyzések (ajánlott)

- Ha a Pi-t csak Tailscale-en éred el, csökkented a kockázatot.
- Állíts be UI jelszót a Settings-ben (Basic Auth).
- Opcionálisan tűzfal: csak a Tailscale interfészen engedd a 8080-at.

---

## Licenc

MIT
