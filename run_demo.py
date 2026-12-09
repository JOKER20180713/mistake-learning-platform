"""Local classroom demo using the existing workspace and real HTTP/PDF paths."""
import argparse
from scripts.seed_demo import seed
from server.student_workspace import create_app
from server.learning import start_worker
from waitress import serve
if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--data-dir',default='data/demo');parser.add_argument('--port',type=int,default=8095);parser.add_argument('--host',default='127.0.0.1')
    args=parser.parse_args()
    app=create_app(seed(args.data_dir));start_worker(app)
    serve(app,host=args.host,port=args.port,threads=8)
