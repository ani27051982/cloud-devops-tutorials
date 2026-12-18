"""Regression: the checker's report on a typical first draft of the task definition.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from ecs_lesson.checks import check_task_definition

FIRST_DRAFT = {
    "family": "orders", "requiresCompatibilities": ["FARGATE"], "networkMode": "awsvpc",
    "cpu": "256", "memory": "4096",
    "executionRoleArn": "arn:aws:iam::123456789012:role/ecsTaskExecutionRole",
    "taskRoleArn": "arn:aws:iam::123456789012:role/ecsTaskExecutionRole",
    "containerDefinitions": [{
        "name": "orders", "image": "orders:latest", "essential": True,
        "portMappings": [{"containerPort": 8080}],
        "environment": [{"name": "PORT", "value": "8080"},
                        {"name": "DATABASE_URL", "value": "postgres://orders:secret@db:5432/orders"}],
        "healthCheck": {"command": ["CMD-SHELL", "curl -f http://localhost:8080/healthz/ready || exit 1"],
                        "interval": 30, "timeout": 5, "retries": 3},
        "logConfiguration": {"logDriver": "awslogs", "options": {"awslogs-group": "/ecs/orders",
                                                                  "awslogs-region": "eu-west-1",
                                                                  "awslogs-stream-prefix": "orders"}},
    }],
}


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check_task_definition(FIRST_DRAFT))
