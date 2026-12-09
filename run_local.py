"""Local-only integration demo; source systems are never started or modified."""
import argparse
from server.application import create_app

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8094)
    parser.add_argument('--data-dir',default=None)
    args = parser.parse_args()
    app=create_app(args.data_dir)
    from server.learning import start_worker
    start_worker(app)
    app.run(host='127.0.0.1',port=args.port,debug=False,use_reloader=False)
