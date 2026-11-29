-- Сжатое фото приёма пищи: JPEG/PNG/WebP из клиента, BLOB в SQLite.
ALTER TABLE meals ADD COLUMN photo_mime TEXT;
ALTER TABLE meals ADD COLUMN photo_data BLOB;
