from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_bcrypt import Bcrypt
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
import tensorflow as tf
import numpy as np
from PIL import Image
import io
import base64
import os
import psycopg2
from datetime import datetime, timedelta
import uuid
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config['JWT_SECRET_KEY'] = os.getenv('JWT_SECRET_KEY', 'fallback-secret-key-change-in-production')
app.config['JWT_ACCESS_TOKEN_EXPIRES'] = timedelta(days=7)

CORS(app)
bcrypt = Bcrypt(app)
jwt = JWTManager(app)

# Database connection
def get_db_connection():
    try:
        conn = psycopg2.connect(
            host=os.getenv('DB_HOST', 'localhost'),
            port=os.getenv('DB_PORT', '5432'),
            database=os.getenv('DB_NAME', 'fruit_app'),
            user=os.getenv('DB_USER', 'postgres'),
            password=os.getenv('DB_PASSWORD', 'password')
        )
        return conn
    except psycopg2.OperationalError as e:
        print(f"[v0] Database connection failed: {e}")
        return None
    except Exception as e:
        print(f"[v0] Unexpected database error: {e}")
        return None

# Initialize database tables
def init_db():
    conn = get_db_connection()
    if conn is None:
        print("[v0] Skipping database initialization - connection failed")
        return False
    
    try:
        cur = conn.cursor()
        
        # Create users table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                email VARCHAR(255) UNIQUE NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                name VARCHAR(100),
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        
        # Create history_entries table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS history_entries (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID REFERENCES users(id) ON DELETE CASCADE,
                fruit VARCHAR(100) NOT NULL,
                label VARCHAR(50) NOT NULL,
                score DECIMAL(3,2) NOT NULL,
                preview_data_url TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        
        conn.commit()
        cur.close()
        conn.close()
        print("[v0] Database tables initialized successfully")
        return True
    except Exception as e:
        print(f"[v0] Database table initialization failed: {e}")
        return False

# Load model and labels at startup
MODEL_PATH = "Fine_Tuning_best.h5"
LABELS_PATH = "label.txt"

model = None
labels = []

def load_model_and_labels():
    global model, labels
    try:
        if os.path.exists(MODEL_PATH):
            model = tf.keras.models.load_model(MODEL_PATH)
            print(f"[v0] Model loaded from {MODEL_PATH}")
        else:
            print(f"[v0] Model file not found at {MODEL_PATH}. Using placeholder.")
            model = None
    except Exception as e:
        print(f"[v0] Error loading model: {e}")
        model = None
    
    try:
        if os.path.exists(LABELS_PATH):
            with open(LABELS_PATH, "r") as f:
                labels = [line.strip() for line in f.readlines()]
            print(f"[v0] Labels loaded: {labels}")
        else:
            print(f"[v0] Labels file not found at {LABELS_PATH}. Using placeholder.")
            labels = ["RipeApple", "RipeBanana", "RipeGrape", "RipeGuava", "RipeOrange", "RipePomegranate", "RipeStrawberry", "RottenApple", "RottenBanana", "RottenGrape", "RottenGuava", "RottenOrange", "RottenPomegranate", "RottenStrawberry", "UnripeApple", "UnripeBanana", "UnripeGrape", "UnripeGuava", "UnripeOrange", "UnripePomegranate", "UnripeStrawberry"]
    except Exception as e:
        print(f"[v0] Error loading labels: {e}")
        labels = ["RipeApple", "RipeBanana", "RipeGrape", "RipeGuava", "RipeOrange", "RripePomegranate", "RipeStrawberry", "RottenApple", "RottenBanana", "RottenGrape", "RottenGuava", "RottenOrange", "RottenPomegranate", "RottenStrawberry", "UnripeApple", "UnripeBanana", "UnripeGrape", "UnripeGuava", "UnripeOrange", "UnripePomegranate", "UnripeStrawberry"]

def parse_label(full_label):
    """Parse the full label into ripeness and fruit name"""
    if full_label.startswith("Ripe"):
        ripeness = "Ripe"
        fruit = full_label.replace("Ripe", "")
    elif full_label.startswith("Rotten"):
        ripeness = "Rotten"
        fruit = full_label.replace("Rotten", "")
    elif full_label.startswith("Unripe"):
        ripeness = "Unripe"
        fruit = full_label.replace("Unripe", "")
    else:
        ripeness = "Unknown"
        fruit = full_label
    
    return ripeness, fruit

# Authentication routes with consistent error format
@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json()
    email = data.get('email')
    password = data.get('password')
    name = data.get('name', '')

    if not email or not password:
        return jsonify({
            'success': False,
            'error': 'Email and password required',
            'code': 'MISSING_FIELDS'
        }), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({
            'success': False,
            'error': 'Database connection failed',
            'code': 'DATABASE_ERROR'
        }), 500

    try:
        cur = conn.cursor()
        
        # Check if user exists
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        if cur.fetchone():
            return jsonify({
                'success': False,
                'error': 'User with this email already exists',
                'code': 'USER_EXISTS'
            }), 400

        # Validate email format
        if '@' not in email or '.' not in email:
            return jsonify({
                'success': False,
                'error': 'Please enter a valid email address',
                'code': 'INVALID_EMAIL'
            }), 400

        # Validate password length
        if len(password) < 6:
            return jsonify({
                'success': False,
                'error': 'Password must be at least 6 characters long',
                'code': 'PASSWORD_TOO_SHORT'
            }), 400

        # Create user
        password_hash = bcrypt.generate_password_hash(password).decode('utf-8')
        
        cur.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
            (email, password_hash, name)
        )
        
        user_id = cur.fetchone()[0]
        
        # Create JWT token
        access_token = create_access_token(identity=str(user_id))
        
        conn.commit()

        return jsonify({
            'success': True,
            'access_token': access_token,
            'user': {
                'id': user_id,
                'email': email,
                'name': name
            }
        }), 201

    except Exception as e:
        conn.rollback()
        return jsonify({
            'success': False,
            'error': 'Server error during registration',
            'code': 'SERVER_ERROR'
        }), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json()
    email = data.get('email')
    password = data.get('password')

    if not email or not password:
        return jsonify({
            'success': False,
            'error': 'Email and password required',
            'code': 'MISSING_FIELDS'
        }), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({
            'success': False,
            'error': 'Database connection failed',
            'code': 'DATABASE_ERROR'
        }), 500

    try:
        cur = conn.cursor()
        
        # Get user
        cur.execute("SELECT id, email, password_hash, name FROM users WHERE email = %s", (email,))
        user = cur.fetchone()
        
        if not user:
            return jsonify({
                'success': False,
                'error': 'Invalid email or password',
                'code': 'INVALID_CREDENTIALS'
            }), 401

        if not bcrypt.check_password_hash(user[2], password):
            return jsonify({
                'success': False,
                'error': 'Invalid email or password',
                'code': 'INVALID_CREDENTIALS'
            }), 401

        # Create JWT token
        access_token = create_access_token(identity=str(user[0]))

        return jsonify({
            'success': True,
            'access_token': access_token,
            'user': {
                'id': user[0],
                'email': user[1],
                'name': user[3]
            }
        }), 200

    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'Server error during login',
            'code': 'SERVER_ERROR'
        }), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

@app.route("/api/profile", methods=["GET"])
@jwt_required()
def profile():
    user_id = get_jwt_identity()
    
    conn = get_db_connection()
    if conn is None:
        return jsonify({'error': 'Database connection failed'}), 500

    try:
        cur = conn.cursor()
        
        cur.execute("SELECT id, email, name FROM users WHERE id = %s", (user_id,))
        user = cur.fetchone()
        
        if not user:
            return jsonify({'error': 'User not found'}), 404

        return jsonify({
            'user': {
                'id': user[0],
                'email': user[1],
                'name': user[2]
            }
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

# History routes
@app.route("/api/history", methods=["GET"])
@jwt_required()
def get_user_history():
    user_id = get_jwt_identity()
    
    conn = get_db_connection()
    if conn is None:
        return jsonify({'error': 'Database connection failed'}), 500

    try:
        cur = conn.cursor()
        
        cur.execute("""
            SELECT id, fruit, label, score, preview_data_url, created_at 
            FROM history_entries 
            WHERE user_id = %s 
            ORDER BY created_at DESC
        """, (user_id,))
        
        entries = []
        for row in cur.fetchall():
            entries.append({
                'id': row[0],
                'fruit': row[1],
                'label': row[2],
                'score': float(row[3]),
                'previewDataUrl': row[4],
                'createdAt': int(row[5].timestamp() * 1000)  # Convert to milliseconds
            })
        
        return jsonify(entries), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

@app.route("/api/history", methods=["POST"])
@jwt_required()
def add_history_entry():
    user_id = get_jwt_identity()
    data = request.get_json()
    
    conn = get_db_connection()
    if conn is None:
        return jsonify({'error': 'Database connection failed'}), 500

    try:
        cur = conn.cursor()
        
        cur.execute("""
            INSERT INTO history_entries (user_id, fruit, label, score, preview_data_url)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
        """, (
            user_id,
            data['fruit'],
            data['label'],
            data['score'],
            data['previewDataUrl']
        ))
        
        entry_id = cur.fetchone()[0]
        conn.commit()

        return jsonify({'id': entry_id, 'message': 'Entry saved'}), 201

    except Exception as e:
        conn.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

@app.route("/api/history/<entry_id>", methods=["DELETE"])
@jwt_required()
def delete_history_entry(entry_id):
    user_id = get_jwt_identity()
    
    conn = get_db_connection()
    if conn is None:
        return jsonify({'error': 'Database connection failed'}), 500

    try:
        cur = conn.cursor()
        
        cur.execute("DELETE FROM history_entries WHERE id = %s AND user_id = %s", (entry_id, user_id))
        conn.commit()
        
        return jsonify({'message': 'Entry deleted'}), 200

    except Exception as e:
        conn.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cur' in locals():
            cur.close()
        if conn:
            conn.close()

# Prediction route (original functionality)
@app.route("/predict", methods=["POST"])
def predict():
    """
    Expects JSON with:
    {
      "image": "data:image/jpeg;base64,..." or base64 string
    }
    Returns:
    {
      "fruit": "Apple",
      "label": "RipeApple",
      "confidence": 0.95,
      "error": null
    }
    """
    try:
        data = request.get_json()
        if not data or "image" not in data:
            return jsonify({"error": "Missing 'image' field"}), 400
        
        image_data = data["image"]
        
        # Handle data URL format
        if image_data.startswith("data:"):
            image_data = image_data.split(",")[1]
        
        # Decode base64
        image_bytes = base64.b64decode(image_data)
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        
        # If model is not loaded, return placeholder prediction
        if model is None:
            return jsonify({
                "fruit": "Apple",
                "label": "RipeApple",
                "confidence": 0.8,
                "error": "Model not loaded. Using placeholder prediction."
            }), 200
        
        # Preprocess image (adjust size based on your model's input)
        img_array = np.array(image.resize((224, 224))) / 255.0
        img_array = np.expand_dims(img_array, axis=0)
        
        # Predict
        predictions = model.predict(img_array, verbose=0)
        predicted_class = np.argmax(predictions[0])
        confidence = float(predictions[0][predicted_class])
        
        # Get the full label from the labels list
        full_label = labels[predicted_class] if predicted_class < len(labels) else "RipeApple"
        
        # Parse the label to get fruit name
        ripeness, fruit_name = parse_label(full_label)
        
        return jsonify({
            "fruit": fruit_name,
            "label": full_label,  # Return the full label for reference
            "confidence": confidence,
            "error": None
        }), 200
    
    except Exception as e:
        print(f"[v0] Prediction error: {e}")
        return jsonify({
            "error": str(e),
            "fruit": "Unknown",
            "label": "RipeApple",
            "confidence": 0.0
        }), 500

@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint"""
    conn = get_db_connection()
    db_status = "connected" if conn else "disconnected"
    if conn:
        conn.close()
    
    return jsonify({
        "status": "ok",
        "model_loaded": model is not None,
        "database": db_status,
        "labels_count": len(labels)
    }), 200

# Initialize everything
print("[v0] Starting Fruit Ripeness Scanner...")
db_initialized = init_db()
load_model_and_labels()
print("[v0] Application started successfully")

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)