import os
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from contextlib import contextmanager
import logging

# Logging sozlash
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def load_postgres_config():
    """PostgreSQL config faylini yuklash"""
    config = {}
    try:
        config_path = os.path.join(os.path.dirname(__file__), 'postgres.env')
        if not os.path.exists(config_path):
            # .env faylidan ham yuklashga urinib ko'rish
            from dotenv import load_dotenv
            load_dotenv(config_path)
            
            config = {
                'host': os.getenv('POSTGRES_HOST', 'localhost'),
                'port': os.getenv('POSTGRES_PORT', '5432'),
                'db_name': os.getenv('POSTGRES_DB', 'drivers'),
                'user': os.getenv('POSTGRES_USER', 'postgres'),
                'password': os.getenv('POSTGRES_PASSWORD', 'lime7380')
            }
            return config
        
        with open(config_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    config[key.strip()] = value.strip()
    except Exception as e:
        logger.error(f"Config faylini yuklashda xatolik: {e}")
        # Default qiymatlar
        config = {
            'host': 'localhost',
            'port': '5432',
            'db_name': 'drivers',
            'user': 'postgres',
            'password': 'lime7380'
        }
    
    return config

config = load_postgres_config()

HOST = config.get('host', 'localhost')
PORT = config.get('port', '5432')
DB_NAME = config.get('db_name', 'drivers')
USER = config.get('user', 'postgres')
PASSWORD = config.get('password', 'lime7380')

# Connection pool
connection_pool = None

def init_connection_pool():
    """Connection poolni ishga tushirish"""
    global connection_pool
    try:
        connection_pool = psycopg2.pool.SimpleConnectionPool(
            minconn=1,
            maxconn=10,
            host=HOST,
            port=PORT,
            database=DB_NAME,
            user=USER,
            password=PASSWORD
        )
        logger.info("Connection pool muvaffaqiyatli yaratildi")
        return connection_pool
    except Exception as e:
        logger.error(f"Connection pool yaratishda xatolik: {e}")
        return None

@contextmanager
def get_connection():
    """Connection olish uchun context manager"""
    conn = None
    try:
        if connection_pool is None:
            init_connection_pool()
        
        conn = connection_pool.getconn()
        yield conn
    except Exception as e:
        logger.error(f"Connection olishda xatolik: {e}")
        raise
    finally:
        if conn:
            connection_pool.putconn(conn)

@contextmanager
def get_cursor(commit=False, dict_cursor=False):
    """Cursor olish uchun context manager"""
    conn = None
    cursor = None
    try:
        with get_connection() as conn:
            cursor_factory = RealDictCursor if dict_cursor else None
            cursor = conn.cursor(cursor_factory=cursor_factory)
            yield cursor
            
            if commit:
                conn.commit()
            else:
                conn.rollback()
    except Exception as e:
        logger.error(f"Cursor olishda xatolik: {e}")
        raise
    finally:
        if cursor:
            cursor.close()

def execute_query(query, params=None, commit=True, fetch=False):
    """
    SQL so'rovni bajarish
    
    Args:
        query: SQL so'rovi
        params: Parametrlar tuple yoki dict ko'rinishida
        commit: Transaction commit qilish
        fetch: Natijani qaytarish (SELECT uchun)
    
    Returns:
        SELECT bo'lsa - natijalar ro'yxati
        INSERT/UPDATE/DELETE bo'lsa - ta'sir qilingan qatorlar soni
    """
    result = None
    
    try:
        query_upper = query.strip().upper()
        is_select = query_upper.startswith('SELECT')
        
        with get_cursor(commit=commit and not is_select, dict_cursor=False) as cursor:
            cursor.execute(query, params)
            
            if is_select and fetch:
                result = cursor.fetchall()
            elif query_upper.startswith(('INSERT', 'UPDATE', 'DELETE')):
                result = cursor.rowcount
            
            # SELECT bo'lsa commit qilmaymiz
            if commit and not is_select:
                cursor.connection.commit()
        
        return result
        
    except psycopg2.Error as e:
        logger.error(f"Database xatolik: {e}")
        logger.error(f"Query: {query}")
        logger.error(f"Params: {params}")
        return None
    except Exception as e:
        logger.error(f"Umumiy xatolik: {e}")
        return None

def fetch_all(query, params=None):
    """Barcha natijalarni olish"""
    return execute_query(query, params, fetch=True)

def fetch_one(query, params=None):
    """Bitta natijani olish"""
    result = execute_query(query, params, fetch=True)
    return result[0] if result else None

def fetch_scalar(query, params=None):
    """Bitta qiymatni olish"""
    result = fetch_one(query, params)
    return result[0] if result else None

def insert(query, params=None):
    """INSERT so'rovni bajarish"""
    return execute_query(query, params, commit=True)

def update(query, params=None):
    """UPDATE so'rovni bajarish"""
    return execute_query(query, params, commit=True)

def delete(query, params=None):
    """DELETE so'rovni bajarish"""
    return execute_query(query, params, commit=True)

def execute_many(query, params_list):
    """Ko'p qatorli so'rovni bajarish"""
    try:
        with get_cursor(commit=True) as cursor:
            cursor.executemany(query, params_list)
            return cursor.rowcount
    except Exception as e:
        logger.error(f"Execute many xatolik: {e}")
        return 0

def check_connection():
    """Database bilan aloqani tekshirish"""
    try:
        with get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
                result = cursor.fetchone()
                return result is not None and result[0] == 1
    except Exception as e:
        logger.error(f"Connection tekshirishda xatolik: {e}")
        return False

def close_pool():
    """Connection poolni yopish"""
    global connection_pool
    if connection_pool:
        connection_pool.closeall()
        logger.info("Connection pool yopildi")

# Auto initialization
init_connection_pool()

# Test uchun
if __name__ == "__main__":
    if check_connection():
        print("✅ Database bilan aloqa muvaffaqiyatli!")
        
        # Test query
        test_result = fetch_one("SELECT version()")
        if test_result:
            print(f"PostgreSQL versiyasi: {test_result[0]}")
    else:
        print("❌ Database bilan aloqa muvaffaqiyatsiz!")