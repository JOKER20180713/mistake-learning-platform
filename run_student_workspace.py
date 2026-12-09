import argparse
from server.student_workspace import create_app
from server.learning import start_worker

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8095)
    parser.add_argument('--data-dir', default=None)
    args = parser.parse_args()
    app = create_app(args.data_dir)
    start_worker(app)
    app.run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)
