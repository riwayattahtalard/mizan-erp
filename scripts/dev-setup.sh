#!/bin/bash

echo "🚀 Setting up Odoo Migration Platform..."

# Create necessary directories
mkdir -p logs backend/static backend/media

# Copy environment file
if [ ! -f .env ]; then
    cp .env.development .env
    echo "✅ Environment file created"
fi

# Start services
echo "🐳 Starting Docker services..."
docker-compose up -d postgres redis

# Wait for database
echo "⏳ Waiting for database..."
sleep 10

# Start backend
docker-compose up -d backend

# Wait for backend
sleep 15

# Run migrations
echo "🗄️ Running database migrations..."
docker-compose exec backend python manage.py migrate

# Create superuser if not exists
echo "👤 Creating superuser..."
docker-compose exec backend python manage.py shell -c "
from apps.users.models import User
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser('admin', 'admin@example.com', 'admin123')
    print('Superuser created: admin / admin123')
else:
    print('Superuser already exists')
"

# Start frontend
docker-compose up -d frontend

echo "✅ Setup complete!"
echo "🌐 Frontend: http://localhost:3000"
echo "🔧 Backend API: http://localhost:8000/api/v1"
echo "👑 Admin: http://localhost:8000/admin"
echo "📊 Credentials: admin / admin123"