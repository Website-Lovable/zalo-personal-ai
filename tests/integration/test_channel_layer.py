"""The Redis channel layer must outlast its own blocking read (redis-py 8 times out at 5s)."""

from channels_redis.core import RedisChannelLayer
from channels_redis.utils import create_pool

from config.settings.base import redis_channel_layers


def test_redis_read_timeout_is_longer_than_the_blocking_receive():
    config = redis_channel_layers("redis://localhost:6379/0")["default"]["CONFIG"]
    layer = RedisChannelLayer(**config)

    socket_timeout = create_pool(layer.hosts[0]).connection_kwargs["socket_timeout"]

    assert socket_timeout >= 2 * layer.brpop_timeout
