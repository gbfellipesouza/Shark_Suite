-- Migracao 002 (Exemplo): Cadastro idempotente de dispositivos de demonstracao

INSERT INTO inventory.devices (device_id, employee_name, label, status)
VALUES
    ('hd-tecnico-01', 'Tecnico01', 'HD Externo - Tecnico 01', 'active'),
    ('hd-tecnico-02', 'Tecnico02', 'HD Externo - Tecnico 02', 'active'),
    ('hd-tecnico-03', 'Tecnico03', 'HD Externo - Tecnico 03', 'active')
ON CONFLICT (device_id) DO NOTHING;
