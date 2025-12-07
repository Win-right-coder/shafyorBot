FROM python:3.9-slim
WORKDIR /prd
COPY . /prd
# RUN pip install --upgrade pip
RUN pip install -r requirements.txt
CMD ["python", "main.py"]