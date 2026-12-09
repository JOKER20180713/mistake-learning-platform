"""Portable loopback demonstration; configure secrets with environment, not source."""
import os
from waitress import serve
from server.application import create_app
from server.learning import start_worker

if __name__=='__main__':
    os.environ['ALLOW_LOCAL_MODEL_CONFIG']='0'
    app=create_app(os.environ.get('DATA_DIR','data/portable-demo'))
    start_worker(app)
    serve(app,host=os.environ.get('BIND_HOST','127.0.0.1'),port=int(os.environ.get('PORT','8080')),threads=24,connection_limit=200,channel_timeout=30)
