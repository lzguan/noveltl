from taskiq import TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import ListRedisScheduleSource, RedisStreamBroker

from src.config import redis_settings


def make_jobs_broker(url: str, queue_name: str = "jobs") -> RedisStreamBroker:
    return RedisStreamBroker(
        url=url,
        queue_name=queue_name,
        consumer_group_name=queue_name,
        # A newly created consumer group reads the stream from its start, so tasks
        # enqueued before the first worker ever started are still delivered.
        consumer_id="0-0",
    )


_url = f"redis://{redis_settings.REDIS_HOST}:{redis_settings.REDIS_PORT}/{redis_settings.JOBS_DATABASE}"
broker = make_jobs_broker(_url)
schedule_source = ListRedisScheduleSource(_url, prefix="jobs-schedules")
scheduler = TaskiqScheduler(broker, sources=[LabelScheduleSource(broker), schedule_source])
