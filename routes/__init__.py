"""Route registration; every URL is registered exactly once."""

from . import auth, admin, teacher, school, reports


def register_blueprints(app):
    for module in (auth, admin, teacher, school, reports):
        app.register_blueprint(module.bp)
