.PHONY: help build up down logs shell test e2e e2e-seed e2e-open clean backup restore

# Default target
help:
	@echo "Available commands:"
	@echo "  build     - Build all Docker images"
	@echo "  up        - Start all services"
	@echo "  down      - Stop all services"
	@echo "  logs      - Show logs for all services"
	@echo "  shell     - Open Django shell"
	@echo "  test      - Run backend + frontend unit tests"
	@echo "  e2e       - Run the Cypress acceptance suite (frontend)"
	@echo "  e2e-open  - Open Cypress interactively"
	@echo "  e2e-seed  - (Re)create the Cypress test data only"
	@echo "  clean     - Clean up Docker resources"
	@echo "  backup    - Create database backup"
	@echo "  restore   - Restore from backup"

# Development commands
build:
	docker-compose build

up:
	docker-compose up -d
	@echo "Services started!"
	@echo "Frontend: http://localhost:3000"
	@echo "Backend: http://localhost:8000"
	@echo "Admin: http://localhost:8000/admin"

down:
	docker-compose down

logs:
	docker-compose logs -f

shell:
	docker-compose exec backend python manage.py shell

test:
	./scripts/test.sh

# Recette automatisée du front (voir frontend/cypress/README.md).
# La pile doit tourner (`make up`) : les tests visent la vraie application.
e2e:
	cd frontend && npm run e2e

e2e-open:
	cd frontend && npm run e2e:open

e2e-seed:
	docker-compose exec backend python manage.py seed_e2e

clean:
	docker-compose down -v
	docker system prune -f

backup:
	./scripts/backup.sh

restore:
	@read -p "Enter backup directory: " backup_dir; \
	./scripts/restore.sh $$backup_dir

# Database commands
migrate:
	docker-compose exec backend python manage.py migrate

makemigrations:
	docker-compose exec backend python manage.py makemigrations

createsuperuser:
	docker-compose exec backend python manage.py createsuperuser

# Production commands
prod-up:
	docker-compose -f docker-compose.prod.yml up -d

prod-down:
	docker-compose -f docker-compose.prod.yml down

prod-logs:
	docker-compose -f docker-compose.prod.yml logs -f