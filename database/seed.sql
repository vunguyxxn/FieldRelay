-- FieldRelay Seed Data (Idempotent, bcrypt-hashed passwords, no plaintext)
-- Default accounts for development/testing:
--   admin / Admin@123 (ADMIN)
--   commander / Cmd@123 (COMMANDER)
--   field01 / Field@123 (FIELD_AGENT)

INSERT IGNORE INTO users (username, password_hash, full_name, role, is_active) VALUES
    ('admin', '$2b$12$iI3qf1mfidkDa.ESTaBL7eysCuBDBPKqoP.PJXdIhRK4oy4.28HqC', 'System Administrator', 'ADMIN', 1),
    ('commander', '$2b$12$nCTT2q/CcXaM5tCjoJarDelRPThXEefqm8UFTaOjyklI.EprH8Yr6', 'Command Center Operator', 'COMMANDER', 1),
    ('field01', '$2b$12$6cfKrZQv3q.aufMRD/zvxOj6OQUasCALK.lkdpJOnmOomEYTZqNwu', 'Field Station Alpha', 'FIELD_AGENT', 1);

INSERT IGNORE INTO stations (station_code, station_name, os_platform, last_ip, status) VALUES
    ('ST-WIN-01', 'Field Station Windows 01', 'Windows 11', NULL, 'OFFLINE'),
    ('ST-MAC-01', 'Field Station macOS 01', 'macOS 15', NULL, 'OFFLINE');
