-- Дефицит/профицит калорий в процентах: 0 для поддержания, 10–20 для похудения и набора.
ALTER TABLE profiles ADD COLUMN calorie_adjust_pct REAL NOT NULL DEFAULT 20;
UPDATE profiles SET calorie_adjust_pct = 0 WHERE goal_type = 'maintain';
