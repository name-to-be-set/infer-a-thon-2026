# Deploying to Render (free tier)

Two services: `orderdesk-api` (FastAPI) + `orderdesk-dashboard` (Streamlit).
The `render.yaml` Blueprint deploys both in one click.

## Steps

1. **Push the project to GitHub**
   ```bash
   git init
   git add .
   git commit -m "WhatsApp Order Desk Agent"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/whatsapp-order-desk.git
   git push -u origin main
   ```
   Check that `.env` and `orders.db` were NOT pushed (both are in `.gitignore`).

2. **Import into Render**
   - Go to https://dashboard.render.com → **New** → **Blueprint**
   - Pick the repository. Render reads `render.yaml` and creates both services.
   - Click **Apply**.

3. **Set your SIE key**
   - In Render, open the `orderdesk-api` service → **Environment**
   - Add `SIE_API_KEY` = your key from console.superlinked.com
   - Save. The service redeploys automatically.

4. **Open the app**
   - Dashboard: `https://orderdesk-dashboard.onrender.com`
   - API docs:  `https://orderdesk-api.onrender.com/docs`

## Free-tier caveats

- **Cold starts:** free services sleep after ~15 min of inactivity; the first
  request takes ~30-50 s to wake them. The dashboard's health check will show
  "Backend not reachable" until the API wakes up — refresh once.
- **Ephemeral disk:** the SQLite database resets when the service restarts.
  The app re-seeds itself (25 SKUs, 10 customers) on every boot, so the demo
  always works; only real orders are lost on restart. For persistence, swap
  `DATABASE_URL` to a hosted Postgres later.
- **`$PORT`:** Render injects the port; both start commands already use it.

## Local development (unchanged)

```bash
python -m uvicorn app.main:app --reload --port 8000
python -m streamlit run frontend/streamlit_app.py --server.port 8501
```
