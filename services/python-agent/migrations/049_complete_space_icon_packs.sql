-- Add the navigation illustrations to the three original EasyJob icon packs.
-- The existing artwork IDs, purchased entitlements and equipped slots stay linked.
UPDATE space_artwork AS artwork
JOIN (
    SELECT 'art:61c7856d47bd33969d455ce4' AS artwork_id, '/images/decoration-icons/orbit-cat/' AS base_path
    UNION ALL SELECT 'art:8ae97fdf16ca3ed58a55a891', '/images/decoration-icons/dew-post/'
    UNION ALL SELECT 'art:95bd10c68fb03cad8d2b63fa', '/images/decoration-icons/yuzu-bird/'
) AS pack ON pack.artwork_id = artwork.artwork_id
SET artwork.assets = JSON_MERGE_PATCH(
        JSON_OBJECT('images', JSON_OBJECT(
            'compose', CONCAT(pack.base_path, 'compose.webp'),
            'draft', CONCAT(pack.base_path, 'draft.webp'),
            'message', CONCAT(pack.base_path, 'message.webp'),
            'bell', CONCAT(pack.base_path, 'bell.webp'),
            'space', CONCAT(pack.base_path, 'space.webp'),
            'assistant', CONCAT(pack.base_path, 'assistant.webp'),
            'sun', CONCAT(pack.base_path, 'sun.webp'),
            'moon', CONCAT(pack.base_path, 'moon.webp'),
            'coin', CONCAT(pack.base_path, 'coin.webp')
        )), artwork.assets
    ),
    artwork.version = artwork.version + 1
WHERE artwork.slot = 'spaceIcons'
    AND JSON_CONTAINS_PATH(artwork.assets, 'all',
        '$.images.compose', '$.images.draft', '$.images.message', '$.images.bell', '$.images.space',
        '$.images.assistant', '$.images.sun', '$.images.moon', '$.images.coin') = 0;
