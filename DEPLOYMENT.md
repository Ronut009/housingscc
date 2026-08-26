# Vercel Deployment Guide

This project is configured and ready for deployment on **Vercel**.

## Prerequisites

1. A [Vercel account](https://vercel.com).
2. A [Firebase project](https://console.firebase.google.com) with:
   - **Firebase Authentication** enabled (Email/Password).
   - **Firebase Realtime Database** or **Firestore** enabled.
   - **Firebase Storage** enabled (for file attachments).

---

## Deployment Steps

### Option A: Deploying via GitHub Integration (Recommended)

1. Push your repository to GitHub / GitLab / Bitbucket.
2. Go to [Vercel Dashboard](https://vercel.com/dashboard) and click **"Add New" -> "Project"**.
3. Select your repository.
4. Set the **Framework Preset** to **Other** (Vercel will automatically detect `vercel.json` and `@vercel/python`).
5. Under **Environment Variables**, add the following keys from your Firebase Console:
   - `FIREBASE_API_KEY`
   - `FIREBASE_AUTH_DOMAIN`
   - `FIREBASE_PROJECT_ID`
   - `FIREBASE_STORAGE_BUCKET`
   - `FIREBASE_MESSAGING_SENDER_ID`
   - `FIREBASE_APP_ID`
   - `FIREBASE_DATABASE_URL` (e.g., `https://<PROJECT_ID>-default-rtdb.firebaseio.com`)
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
4. Follow the prompts and set up environment variables when prompted or in the Vercel Dashboard.

---

## Verification & Health Check

After deployment:
- Open your deployed URL (e.g. `https://your-app.vercel.app`).
- Verify access to `/api/config`.
- Sign in / register a user and verify that records persist seamlessly.
