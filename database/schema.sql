-- FieldRelay MySQL / MariaDB Schema (7 Tables, 3NF)
-- Engine: InnoDB | Charset: utf8mb4 | Collation: utf8mb4_unicode_ci

CREATE TABLE IF NOT EXISTS users (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    username VARCHAR(64) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(128) NOT NULL,
    role ENUM('ADMIN', 'COMMANDER', 'FIELD_AGENT') NOT NULL DEFAULT 'FIELD_AGENT',
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS stations (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    station_code VARCHAR(32) NOT NULL,
    station_name VARCHAR(128) NOT NULL,
    os_platform VARCHAR(64) NOT NULL,
    last_ip VARCHAR(45) NULL,
    status ENUM('ONLINE', 'OFFLINE', 'TRANSFERRING') NOT NULL DEFAULT 'OFFLINE',
    last_seen_at DATETIME(3) NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_stations_code (station_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS missions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    mission_code VARCHAR(32) NOT NULL,
    station_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT UNSIGNED NOT NULL,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(64) NOT NULL,
    location VARCHAR(200) NULL,
    latitude DECIMAL(9, 6) NULL,
    longitude DECIMAL(9, 6) NULL,
    priority ENUM('CRITICAL', 'HIGH', 'NORMAL', 'LOW') NOT NULL DEFAULT 'NORMAL',
    status ENUM('RECEIVING', 'PENDING_REVIEW', 'APPROVED', 'DISPATCHED', 'REJECTED', 'FAILED') NOT NULL DEFAULT 'RECEIVING',
    description TEXT NULL,
    command_note TEXT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uq_missions_code (mission_code),
    KEY idx_missions_priority_status_created (priority, status, created_at),
    KEY idx_missions_station_id (station_id),
    KEY idx_missions_user_id (user_id),
    CONSTRAINT fk_missions_station
        FOREIGN KEY (station_id) REFERENCES stations (id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_missions_user
        FOREIGN KEY (user_id) REFERENCES users (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS mission_files (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    mission_id BIGINT UNSIGNED NOT NULL,
    file_role ENUM('ORIGINAL', 'THUMBNAIL', 'DISPATCH') NOT NULL DEFAULT 'ORIGINAL',
    original_name VARCHAR(255) NOT NULL,
    stored_path VARCHAR(512) NOT NULL,
    file_size BIGINT UNSIGNED NOT NULL DEFAULT 0,
    mime_type VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream',
    sha256_expected CHAR(64) NOT NULL,
    sha256_actual CHAR(64) NULL,
    is_verified TINYINT(1) NOT NULL DEFAULT 0,
    total_chunks INT UNSIGNED NOT NULL DEFAULT 0,
    received_chunks INT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (id),
    KEY idx_mission_files_mission_role (mission_id, file_role),
    KEY idx_mission_files_verified (is_verified),
    CONSTRAINT fk_mission_files_mission
        FOREIGN KEY (mission_id) REFERENCES missions (id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS transfer_sessions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    file_id BIGINT UNSIGNED NOT NULL,
    transfer_uid CHAR(36) NOT NULL,
    direction ENUM('CLIENT_TO_SERVER', 'SERVER_TO_CLIENT') NOT NULL DEFAULT 'CLIENT_TO_SERVER',
    started_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    completed_at DATETIME(3) NULL,
    packets_sent INT UNSIGNED NOT NULL DEFAULT 0,
    packets_lost INT UNSIGNED NOT NULL DEFAULT 0,
    packets_retransmitted INT UNSIGNED NOT NULL DEFAULT 0,
    packets_out_of_order INT UNSIGNED NOT NULL DEFAULT 0,
    packets_corrupted INT UNSIGNED NOT NULL DEFAULT 0,
    avg_rtt_ms DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    avg_speed_kbps DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    simulated_loss_pct DECIMAL(5, 2) NOT NULL DEFAULT 0.00,
    simulated_reorder_pct DECIMAL(5, 2) NOT NULL DEFAULT 0.00,
    result ENUM('IN_PROGRESS', 'COMPLETED', 'PAUSED', 'FAILED', 'HASH_MISMATCH') NOT NULL DEFAULT 'IN_PROGRESS',
    PRIMARY KEY (id),
    UNIQUE KEY uq_transfer_sessions_uid (transfer_uid),
    KEY idx_transfer_sessions_file_id (file_id),
    KEY idx_transfer_sessions_result_started (result, started_at),
    CONSTRAINT fk_transfer_sessions_file
        FOREIGN KEY (file_id) REFERENCES mission_files (id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS mission_messages (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    mission_id BIGINT UNSIGNED NOT NULL,
    sender_user_id BIGINT UNSIGNED NOT NULL,
    sender_role ENUM('COMMAND_CENTER', 'FIELD_STATION') NOT NULL,
    content TEXT NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_mission_messages_mission_created (mission_id, created_at),
    CONSTRAINT fk_mission_messages_mission
        FOREIGN KEY (mission_id) REFERENCES missions (id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_mission_messages_sender
        FOREIGN KEY (sender_user_id) REFERENCES users (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id BIGINT UNSIGNED NULL,
    station_id BIGINT UNSIGNED NULL,
    action VARCHAR(64) NOT NULL,
    detail TEXT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_audit_logs_created (created_at),
    KEY idx_audit_logs_action (action),
    KEY idx_audit_logs_user_id (user_id),
    KEY idx_audit_logs_station_id (station_id),
    CONSTRAINT fk_audit_logs_user
        FOREIGN KEY (user_id) REFERENCES users (id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_audit_logs_station
        FOREIGN KEY (station_id) REFERENCES stations (id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
