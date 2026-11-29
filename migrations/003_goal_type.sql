-- Цель дневника: похудение, поддержание веса или набор мышечной массы.
ALTER TABLE profiles ADD COLUMN goal_type TEXT NOT NULL DEFAULT 'loss';
