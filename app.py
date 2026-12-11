import os
from flask import Flask

from routes.edits import edits_bp
from routes.export import export_bp
from routes.files import files_bp
from routes.search import search_bp
from services.reader_cache import ReaderCache, reader_cache  # noqa: F401

app = Flask(__name__)

app.register_blueprint(files_bp)
app.register_blueprint(search_bp)
app.register_blueprint(edits_bp)
app.register_blueprint(export_bp)


if __name__ == '__main__':
    # Start on port 5000 (enable debug reloader only when FLASK_DEBUG=1)
    debug_mode = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true')
    app.run(host='127.0.0.1', port=5000, debug=debug_mode)
