# 1. Use an existing Python image
FROM python:3.11-slim

# 2. Set the working directory inside the container
WORKDIR /app

# 3. Copy the requirements file first
COPY requirements.txt .

# 4. Install the dependencies
RUN pip install --no-cache-dir -r requirements.txt

# 5. Copy the rest of the app files
COPY . .
EXPOSE 8080

# 6. Set environment variables
RUN useradd -m app
USER app

# 7. Define the command to run the app
CMD ["python", "manage.py", "runserver", "0.0.0.0:8080"]