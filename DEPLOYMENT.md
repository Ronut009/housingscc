# Supabase Database Migration & Vercel Deployment Guide

This repository is configured for **live database persistence using Supabase PostgreSQL** and serverless deployment on **Vercel**.

---

## Step 1: Initialize Database Schema in Supabase

1. Open your [Supabase Dashboard](https://supabase.com/dashboard).
2. Go to **SQL Editor** -> **New Query**.
3. Copy the full contents of [`supabase_schema.sql`](file:///c:/Users/Ronit/AppData/Local/Temp/opencode/housingscc/supabase_schema.sql) and paste it into the editor.
4. Click **Run**.
   *This creates all 8 tables (`users`, `residents`, `notices`, `circulars`, `events`, `complaints`, `maintenance`, `emergency_alerts`), primary identity keys, JSONB fields, performance indexes, and RLS policies.*

---

## Step 2: Migrate Local JSON Data to Supabase

1. Ensure your `.env` file inside `backend/.env` contains:
   ```env
   SUPABASE_URL=https://your-project.supabase.co
   SUPABASE_SERVICE_ROLE_KEY=your_supabase_service_role_key
   ```
2. Run the migration script from your terminal:
   ```bash
   python backend/migrate_to_supabase.py
   ```
3. Copy the output SQL sequence reset commands and run them in **Supabase SQL Editor** to align PostgreSQL auto-incrementing identity primary keys:
   ```sql
   SELECT setval(pg_get_serial_sequence('public.residents', 'id'), coalesce(max(id), 0) + 1, false) FROM public.residents;
   SELECT setval(pg_get_serial_sequence('public.notices', 'id'), coalesce(max(id), 0) + 1, false) FROM public.notices;
   SELECT setval(pg_get_serial_sequence('public.circulars', 'id'), coalesce(max(id), 0) + 1, false) FROM public.circulars;
   SELECT setval(pg_get_serial_sequence('public.events', 'id'), coalesce(max(id), 0) + 1, false) FROM public.events;
   SELECT setval(pg_get_serial_sequence('public.complaints', 'id'), coalesce(max(id), 0) + 1, false) FROM public.complaints;
   SELECT setval(pg_get_serial_sequence('public.maintenance', 'id'), coalesce(max(id), 0) + 1, false) FROM public.maintenance;
   SELECT setval(pg_get_serial_sequence('public.emergency_alerts', 'id'), coalesce(max(id), 0) + 1, false) FROM public.emergency_alerts;
   ```

---

## Step 3: Vercel Deployment & Environment Setup

1. Go to your **Vercel Dashboard** -> **Project Settings** -> **Environment Variables**.
2. Add the following keys:
   - `SUPABASE_URL`: Your Supabase Project URL.
   - `SUPABASE_SERVICE_ROLE_KEY` (or `SUPABASE_KEY`): Secret Service Role API key or API Key.
3. Trigger a redeploy on Vercel.

---

## Step 4: Verification

- Open your deployed app (e.g., `https://your-app.vercel.app`).
- Test login, notices creation, complaints submission, or maintenance record creation.
- Check your Supabase Dashboard **Table Editor** to confirm records are written and read live in PostgreSQL!
