# Copia este archivo a secrets.py y rellena tus datos.
# Si lo dejas vacío (o no existe secrets.py), la Pico arranca en modo AP:
#   red:      TikCurator
#   clave:    tikcurator123
#   web:      http://192.168.4.1/
WIFI_SSID = ""
WIFI_PASS = ""

# Opcional: nombre que anuncia la Pico por mDNS (no siempre disponible).
HOSTNAME = "tikcurator"

# Pines del lector microSD por SPI (valores por defecto, SPI0).
SD_SPI_ID = 0
SD_SCK = 18
SD_MOSI = 19
SD_MISO = 16
SD_CS = 17
SD_BAUDRATE = 4_000_000
