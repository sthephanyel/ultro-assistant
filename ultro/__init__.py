import logging

# Sem log.setup() (ex.: nos testes) os registros do pacote são descartados em silêncio.
logging.getLogger("ultro").addHandler(logging.NullHandler())
