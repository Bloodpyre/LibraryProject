"""Регистрация HTTP-маршрутов (blueprints)."""


def register_blueprints(app) -> None:
    from .admin import admin_bp
    from .auth import auth_bp
    from .main import main_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
