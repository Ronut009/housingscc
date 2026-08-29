-- ============================================================================
-- Supabase Sequence Reset Script for Housing Society Application
-- Run this in Supabase Dashboard -> SQL Editor -> New Query
-- ============================================================================

SELECT setval(pg_get_serial_sequence('public.residents', 'id'), COALESCE((SELECT MAX(id) FROM public.residents), 1));
SELECT setval(pg_get_serial_sequence('public.notices', 'id'), COALESCE((SELECT MAX(id) FROM public.notices), 1));
SELECT setval(pg_get_serial_sequence('public.circulars', 'id'), COALESCE((SELECT MAX(id) FROM public.circulars), 1));
SELECT setval(pg_get_serial_sequence('public.events', 'id'), COALESCE((SELECT MAX(id) FROM public.events), 1));
SELECT setval(pg_get_serial_sequence('public.complaints', 'id'), COALESCE((SELECT MAX(id) FROM public.complaints), 1));
SELECT setval(pg_get_serial_sequence('public.maintenance', 'id'), COALESCE((SELECT MAX(id) FROM public.maintenance), 1));
SELECT setval(pg_get_serial_sequence('public.emergency_alerts', 'id'), COALESCE((SELECT MAX(id) FROM public.emergency_alerts), 1));
