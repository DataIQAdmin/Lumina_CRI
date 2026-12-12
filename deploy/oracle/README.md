# Lumi AI on the app link: Oracle Cloud free server

This puts the Lumina backend and the Lumi AI model (Ollama + `qwen2.5:7b`) on one Oracle Cloud "Always Free"
server, so the app link shows **AI model online** and answers every question, as a local run does.

```
Any browser ──► App link (Vercel) ──► Oracle free server ──────────────────► Neon database
                                       ├── Caddy (HTTPS)
                                       ├── Backend (Django, gunicorn)
                                       └── Ollama + qwen2.5:7b  (127.0.0.1 only)
```

* **Cost:** ₹0 on Oracle's Always Free tier (Arm server, up to 4 CPUs and 24 GB of memory).
* **Speed:** quick questions about 1 s; questions that need the model about 1–2 minutes (no GPU).
* **Customer data:** the model runs on the same server as the backend, so questions and answers never go to an
  outside AI service. `backend/ai/guard.py` refuses any model at a public address.
* **For a demo or testing.** For a real bank, the bank's security team must approve the cloud and region.

Files in this folder:

| File | What it is |
|---|---|
| `setup.sh` | Installs everything on the server; safe to run again |
| `backend.env.example` | The settings to fill in (becomes `/etc/lumina/backend.env` on the server) |
| `lumina-backend.service` | Keeps the backend running, and restarts it after a crash or reboot |
| `Caddyfile` | HTTPS in front of the backend, with a free certificate |

## Step 1: Create the Oracle account (company account, not personal)

1. Go to <https://www.oracle.com/cloud/free/> and sign up.
2. Pick **India West (Mumbai)** or **India South (Hyderabad)** as the home region. It cannot be changed later.
3. A card is asked for verification only. The Always Free resources below are not charged.

## Step 2: Create the server

1. Oracle Cloud console > **Compute** > **Instances** > **Create instance**.
2. **Image:** Canonical Ubuntu 22.04 (Arm / aarch64).
3. **Shape:** Ampere > **VM.Standard.A1.Flex**, **4 OCPUs**, **24 GB** memory (all within Always Free).
4. **Networking:** keep "Assign a public IPv4 address".
5. **SSH keys:** download the private key (keep it safe; it is the only way in).
6. **Boot volume:** 100 GB.
7. Click **Create**. If it says "Out of capacity", try another availability domain or try again later.
8. Note the server's **public IP**.

## Step 3: Open the web ports in Oracle's network

1. Instance > **Subnet** > **Default Security List** > **Add Ingress Rules**.
2. Source CIDR `0.0.0.0/0`, TCP, destination port **80**. Add a second rule for port **443**.
3. Do **not** open port 11434 (Ollama) or 8000 (backend). They stay inside the server.

## Step 4: Run the setup script on the server

From your computer (PowerShell), copy this folder to the server and log in:

```powershell
scp -i <path-to-private-key> -r deploy/oracle ubuntu@<public-ip>:~/oracle
```
```powershell
ssh -i <path-to-private-key> ubuntu@<public-ip>
```

On the server:

```bash
cd ~/oracle
bash setup.sh <public-ip>
```

Until the Lumi AI changes are merged into `main`, use the `pravallika` branch instead:

```bash
BRANCH=pravallika bash setup.sh <public-ip>
```

The first run stops at "Now fill in the secrets". This takes 10–20 minutes, mostly the model download (4.7 GB).

## Step 5: Fill in the settings

```bash
nano /etc/lumina/backend.env
```

Replace every `<...>` with the values from **Render > lumina-cri-api > Environment**: `DATABASE_URL`,
`FIELD_ENCRYPTION_KEY`, `DJANGO_SECRET_KEY`, `SYNC_RUNNER_TOKEN`. Use the **same** database and key as Render and
your local `.env`, or the app shows different data. Never paste these values into chat, email or git.

Save (Ctrl+O, Enter, Ctrl+X) and run the script again:

```bash
bash setup.sh <public-ip>
```

It ends with `Done. Backend: https://<ip-with-dashes>.sslip.io/api/health/`.

## Step 6: Check the backend

Open `https://<ip-with-dashes>.sslip.io/api/health/` in a browser. It should answer.

On the server, check that the model is reachable:

```bash
curl -s http://127.0.0.1:11434/v1/models
```

It should list `qwen2.5:7b`.

## Step 7: Point the app link at the new server

In `frontend/vercel.json`, replace both `https://lumina-cri-api-ju14.onrender.com` with
`https://<ip-with-dashes>.sslip.io`. Merge it into `main` through a pull request; Vercel redeploys by itself.
Also update the same address in `.github/workflows/scheduled-sync.yml` and `keep-awake.yml`.

## Step 8: Check Lumi AI on the app link

1. Open the app link and sign in.
2. Open `/t/axis/api/assistant/status/` in the same browser: it should show `{"model": true}`.
3. Open Lumi AI: the status line says the model is online.
4. Ask a quick question (`customers in Pune`) and an open one (`Give me a short summary of our customer data`).

## Everyday tasks

| Task | Command (on the server) |
|---|---|
| Update to the newest code | `cd /opt/lumina/repo && git pull && sudo systemctl restart lumina-backend` |
| See the backend's log | `journalctl -u lumina-backend -n 100` |
| See Ollama's log | `journalctl -u ollama -n 100` |
| Restart everything | `sudo systemctl restart ollama lumina-backend caddy` |
| Use a smaller, faster model | `ollama pull qwen3:4b`, set `LLM_MODEL=qwen3:4b` in `/etc/lumina/backend.env`, then restart `lumina-backend` |

## If something does not work

| Problem | Fix |
|---|---|
| `https://…sslip.io` does not open | Ports 80 and 443 must be open in step 3; `sudo systemctl status caddy` shows certificate errors |
| Status shows `{"model": false}` | `systemctl status ollama`; `curl http://127.0.0.1:11434/v1/models` must list the model |
| App link shows "Forbidden (CSRF)" on sign-in | Check `CSRF_TRUSTED_ORIGINS` in `/etc/lumina/backend.env` has the app link's address |
| Answers time out | Raise `LLM_TIMEOUT_SECONDS`, or use `qwen3:4b` |
| Server was stopped by Oracle | Always Free servers that sit idle can be reclaimed; start it again from the console |
