from adapters.aurora_nova import CONFIG_AURORA_NOVA, AuroraNova
from adapters.connect_sesion import CONFIG_SESION_NOVA, SesionConnect

INSTANCIA = "12345678-1234-1234-1234-123456789012"


def _comprobar(config: object) -> None:
    assert config.connect_timeout == 1  # type: ignore[attr-defined]
    assert 2 <= config.read_timeout <= 3  # type: ignore[attr-defined]
    assert config.retries["total_max_attempts"] == 1  # type: ignore[attr-defined]


def test_configs_cortas_para_el_limite_de_connect() -> None:
    _comprobar(CONFIG_AURORA_NOVA)
    _comprobar(CONFIG_SESION_NOVA)
    assert CONFIG_AURORA_NOVA.region_name == "eu-west-1"
    assert CONFIG_SESION_NOVA.region_name == "eu-central-1"


def test_los_clientes_reales_usan_esas_configs() -> None:
    aurora = AuroraNova.crear("arn:c", "arn:s", "db")
    sesion = SesionConnect.desde_entorno({"CONNECT_INSTANCE_ID": INSTANCIA})

    assert aurora._cliente.meta.config.read_timeout == CONFIG_AURORA_NOVA.read_timeout
    assert sesion._connect.meta.config.connect_timeout == 1
    assert sesion._qconnect.meta.config.read_timeout == CONFIG_SESION_NOVA.read_timeout
