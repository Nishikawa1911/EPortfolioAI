# main.py - үйлесімділік қабаты: `uvicorn main:app`, start.py, run.bat/run.sh, Visual Studio өзгеріссіз жұмыс істейді.
# Барлық логика app/ пакетінде (app/main.py -> create_app()).
from app.main import create_app

app = create_app()
