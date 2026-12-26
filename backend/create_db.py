#!/usr/bin/env python3
"""
Simple script to create PostgreSQL database for ACME ERP
"""
import os
import sys
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

def create_database():
    """Create PostgreSQL database and user"""
    
    # Database configuration
    db_name = 'mizan_erp_db'
    db_user = 'mizanerp'
    db_password = 'mizanerp123'
    
    print("Creating PostgreSQL database for ACME ERP...")
    print(f"Database: {db_name}")
    print(f"User: {db_user}")
    
    # Connection parameters to try
    connection_params = [
        # Try with current user, no password
        {
            'host': 'localhost',
            'port': '5432',
            'user': os.environ.get('USER'),
            'database': 'postgres'
        },
        # Try with postgres user, no password
        {
            'host': 'localhost',
            'port': '5432',
            'user': 'postgres',
            'database': 'postgres'
        },
        # Try with localhost socket
        {
            'host': '/tmp',
            'user': os.environ.get('USER'),
            'database': 'postgres'
        }
    ]
    
    for i, params in enumerate(connection_params):
        try:
            print(f"\nAttempt {i+1}: Connecting with user '{params.get('user')}' on host '{params.get('host')}'...")
            
            conn = psycopg2.connect(**params)
            conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
            cursor = conn.cursor()
            
            print("✅ Connected successfully!")
            
            # Create user
            try:
                cursor.execute(f"""
                    CREATE USER {db_user} WITH 
                    PASSWORD '{db_password}' 
                    CREATEDB 
                    SUPERUSER;
                """)
                print(f"✅ Created user: {db_user}")
            except psycopg2.errors.DuplicateObject:
                print(f"ℹ️  User {db_user} already exists")
            except Exception as e:
                print(f"⚠️  Error creating user: {e}")
            
            # Create database
            try:
                cursor.execute(f"CREATE DATABASE {db_name} OWNER {db_user};")
                print(f"✅ Created database: {db_name}")
            except psycopg2.errors.DuplicateDatabase:
                print(f"ℹ️  Database {db_name} already exists")
            except Exception as e:
                print(f"⚠️  Error creating database: {e}")
            
            # Test connection to new database
            cursor.close()
            conn.close()
            
            # Test connection with new user
            try:
                test_conn = psycopg2.connect(
                    host='localhost',
                    port='5432',
                    user=db_user,
                    password=db_password,
                    database=db_name
                )
                test_cursor = test_conn.cursor()
                test_cursor.execute("SELECT version();")
                version = test_cursor.fetchone()[0]
                print(f"✅ Test connection successful!")
                print(f"PostgreSQL version: {version[:50]}...")
                test_cursor.close()
                test_conn.close()
                
                print(f"\n🎉 PostgreSQL setup completed successfully!")
                print(f"Database: {db_name}")
                print(f"User: {db_user}")
                print(f"Password: {db_password}")
                return True
                
            except Exception as e:
                print(f"❌ Test connection failed: {e}")
                return False
                
        except psycopg2.OperationalError as e:
            print(f"❌ Connection failed: {e}")
            continue
        except Exception as e:
            print(f"❌ Unexpected error: {e}")
            continue
    
    print("\n❌ All connection attempts failed.")
    print("\n🔧 Manual setup instructions:")
    print("1. Make sure PostgreSQL is running:")
    print("   brew services start postgresql@14")
    print("2. Connect to PostgreSQL as superuser:")
    print("   psql postgres")
    print("3. Create user and database:")
    print(f"   CREATE USER {db_user} WITH PASSWORD '{db_password}' CREATEDB SUPERUSER;")
    print(f"   CREATE DATABASE {db_name} OWNER {db_user};")
    print("4. Test connection:")
    print(f"   psql -U {db_user} -d {db_name}")
    
    return False

if __name__ == "__main__":
    if not create_database():
        sys.exit(1)
