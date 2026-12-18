-- Migracao 003: Suporte a codigo permanente reutilizavel por HD, desativacao temporaria e vinculacao de hardware (anti-clonagem)
-- Incremental, idempotente e reversivel. Nao altera clients, assets ou inventories.

-- 1) inventory.provisioning_codes: suportar codigos permanentes reutilizaveis sem apagar os codigos legados
ALTER TABLE inventory.provisioning_codes
    ADD COLUMN IF NOT EXISTS code_type VARCHAR(20) NOT NULL DEFAULT 'one_time',
    ADD COLUMN IF NOT EXISTS is_reusable BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS activation_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS last_used_by_machine VARCHAR(150),
    ADD COLUMN IF NOT EXISTS last_used_from_ip VARCHAR(64),
    ADD COLUMN IF NOT EXISTS revoked_reason TEXT;

ALTER TABLE inventory.provisioning_codes
    ALTER COLUMN expires_at DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'valid_provisioning_code_type'
          AND conrelid = 'inventory.provisioning_codes'::regclass
    ) THEN
        ALTER TABLE inventory.provisioning_codes
            ADD CONSTRAINT valid_provisioning_code_type
            CHECK (code_type IN ('one_time', 'permanent'));
    END IF;
END $$;

ALTER TABLE inventory.provisioning_codes
    DROP CONSTRAINT IF EXISTS valid_provisioning_expiry;

ALTER TABLE inventory.provisioning_codes
    ADD CONSTRAINT valid_provisioning_expiry
    CHECK (
        (code_type = 'permanent' AND expires_at IS NULL)
        OR (expires_at IS NOT NULL AND expires_at > created_at)
    );

CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_codes_one_active_permanent
    ON inventory.provisioning_codes (device_db_id)
    WHERE code_type = 'permanent' AND revoked_at IS NULL;

-- 2) inventory.devices: status 'disabled' (suspensao temporaria) + vinculacao fisica do HD
ALTER TABLE inventory.devices
    DROP CONSTRAINT IF EXISTS devices_status_check;

ALTER TABLE inventory.devices
    ADD CONSTRAINT devices_status_check
    CHECK (status IN ('active', 'disabled', 'revoked'));

ALTER TABLE inventory.devices
    ADD COLUMN IF NOT EXISTS bound_volume_serial VARCHAR(32),
    ADD COLUMN IF NOT EXISTS bound_disk_serial_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS hardware_bound_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS hardware_binding_mode VARCHAR(20) NOT NULL DEFAULT 'tofu';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'valid_hardware_binding_mode'
          AND conrelid = 'inventory.devices'::regclass
    ) THEN
        ALTER TABLE inventory.devices
            ADD CONSTRAINT valid_hardware_binding_mode
            CHECK (hardware_binding_mode IN ('tofu', 'strict', 'off'));
    END IF;
END $$;

-- 3) inventory.device_credentials: rastrear codigo emissor, fingerprint da maquina e serial de volume do HD
ALTER TABLE inventory.device_credentials
    ADD COLUMN IF NOT EXISTS issued_by_code_id BIGINT REFERENCES inventory.provisioning_codes(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS machine_fingerprint VARCHAR(64),
    ADD COLUMN IF NOT EXISTS hd_volume_serial VARCHAR(32);

CREATE INDEX IF NOT EXISTS idx_device_credentials_machine
    ON inventory.device_credentials (device_db_id, machine_name);
