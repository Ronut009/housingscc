# Vercel Deployment Guide (Supabase Auth & Storage)

This project is configured and ready for deployment on **Vercel** with **Supabase Auth & Storage**.

## Prerequisites

1. A [Vercel account](https://vercel.com).
2. A [Supabase project](https://supabase.com) with:
   - **Supabase Authentication** enabled (Email/Password).
   - **Supabase Storage** bucket named `uploads` (set to Public).

---

## Deployment Steps

### Option A: Deploying via GitHub Integration (Recommended)

1. Push your repository to GitHub / GitLab / Bitbucket.
2. Go to [Vercel Dashboard](https://vercel.com/dashboard) and click **"Add New" -> "Project"**.
3. Select your repository.
4. Set the **Framework Preset** to **Other**.
5. Under **Environment Variables**, add the following keys from your Supabase Dashboard (**Project Settings > API**):
   - `SUPABASE_URL` (e.g. `https://your-project.supabase.co`)
   - `SUPABASE_KEY` (e.g. `anon` public key or `service_role` key)
6. Click **Deploy**.

---

### Option B: Deploying via Vercel CLI

1. Install the Vercel CLI:
   ```bash
   npm i -g vercel
   ```
2. Log in to Vercel:
   ```bash
   vercel login
   ```
3. Run the deployment command from the project root:
   ```bash
   vercel
   ```
4. Follow the prompts and set up environment variables (`SUPABASE_URL`, `SUPABASE_KEY`) in the Vercel Dashboard.

---

## Verification & Health Check

After deployment:
- Open your deployed URL (e.g. `https://your-app.vercel.app`).
- Verify access to `/api/config`.
- Sign up / sign in a user to verify Supabase Auth execution.
