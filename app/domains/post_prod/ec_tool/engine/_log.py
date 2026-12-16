import logging


def get_logger(name=None):
    return logging.getLogger("app.post_prod.ec_tool." + (name or "engine"))
