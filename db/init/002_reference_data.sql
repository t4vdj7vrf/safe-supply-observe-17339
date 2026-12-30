-- Reference nodes for the synthetic supply network.
-- wh-b is the warehouse whose clock runs 180 seconds fast. Recording
-- the offset here mirrors the clock_offset_sec stamps on its scans, so
-- operators can cross check skew estimates against the registry.

INSERT INTO warehouses (warehouse, clock_offset_sec) VALUES
    ('wh-a', 0),
    ('wh-b', 180),
    ('wh-c', 0)
ON CONFLICT (warehouse) DO UPDATE
    SET clock_offset_sec = EXCLUDED.clock_offset_sec;

INSERT INTO carriers (carrier) VALUES
    ('carrier-one'),
    ('carrier-two')
ON CONFLICT (carrier) DO NOTHING;

INSERT INTO suppliers (supplier) VALUES
    ('sup-north'),
    ('sup-east'),
    ('sup-south'),
    ('sup-west')
ON CONFLICT (supplier) DO NOTHING;
