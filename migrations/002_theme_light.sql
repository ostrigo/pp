-- Тема интерфейса: только «светлая» и «тёмная», по умолчанию светлая.
-- Системная тема убрана по требованию заказчика.
UPDATE profiles SET theme = 'light'
WHERE theme IS NULL OR theme NOT IN ('light', 'dark');
