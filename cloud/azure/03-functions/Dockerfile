# syntax=docker/dockerfile:1
# The orders function app in the Functions host image, for local integration tests.
# Author: Animesh Kumar Dubey
#
# Same layout as a custom-container deployment: dependencies into the image's Python,
# the app in /home/site/wwwroot. AzureWebJobsStorage is passed at run time (Azurite).
FROM mcr.microsoft.com/azure-functions/python:4.1056.250-2-python3.13
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true \
    FUNCTIONS_WORKER_RUNTIME=python
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt
COPY host.json function_app.py /home/site/wwwroot/
COPY orders_fn /home/site/wwwroot/orders_fn
