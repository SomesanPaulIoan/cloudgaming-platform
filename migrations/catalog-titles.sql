CREATE TABLE IF NOT EXISTS catalog_titles (
    app_id integer PRIMARY KEY,
    state text NOT NULL CHECK (state IN (
        'INSTALLED',
        'AUTHENTICATION_REQUIRED',
        'TESTING',
        'READY',
        'INCOMPATIBLE'
    )),
    commercial_authorized boolean NOT NULL DEFAULT false,
    free_to_play boolean NOT NULL DEFAULT false,
    cover_path text,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO catalog_titles (app_id, state, free_to_play, cover_path)
VALUES
    (271590, 'INSTALLED', false, '/static/art/gta-v-legacy.jpg'),
    (3240220, 'INSTALLED', false, '/static/art/gta-v-enhanced.jpg'),
    (1174180, 'INSTALLED', false, '/static/art/library-1174180.jpg'),
    (990080, 'INSTALLED', false, '/static/art/library-990080.jpg'),
    (1091500, 'INSTALLED', false, '/static/art/library-1091500.jpg'),
    (730, 'INSTALLED', true, '/static/art/library-730.jpg'),
    (570, 'TESTING', true, '/static/art/library-570.jpg'),
    (2357570, 'AUTHENTICATION_REQUIRED', true, '/static/art/library-2357570.jpg'),
    (578080, 'TESTING', true, '/static/art/library-578080.jpg'),
    (236390, 'TESTING', true, '/static/art/library-236390.jpg'),
    (230410, 'AUTHENTICATION_REQUIRED', true, '/static/art/library-230410.jpg')
ON CONFLICT (app_id) DO NOTHING;
