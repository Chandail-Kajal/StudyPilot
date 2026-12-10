import sys
import os

# Add backend directory to sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient
from main import app
from database import get_db

client = TestClient(app)

def test_forgot_and_reset_password_flow():
    print("\n--- 1. Register a test user with old password ---")
    test_email = "test_reset_flow@example.com"
    old_password = "OldPassword123!"
    new_password = "NewSecretPassword456!"

    # Clean up any existing test user
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE email = ?", (test_email,))
    existing = cursor.fetchone()
    if existing:
        u_id = existing["id"]
        cursor.execute("DELETE FROM tokens WHERE user_id = ?", (u_id,))
        cursor.execute("DELETE FROM password_resets WHERE user_id = ?", (u_id,))
        cursor.execute("DELETE FROM user_plans WHERE user_id = ?", (u_id,))
        cursor.execute("DELETE FROM users WHERE id = ?", (u_id,))
        conn.commit()
    conn.close()

    # Register user
    reg_res = client.post("/api/auth/register", json={
        "name": "Password Reset Tester",
        "email": test_email,
        "password": old_password,
        "role": "competitive_exam",
        "exam_name": "UGC NET CS"
    })
    assert reg_res.status_code == 200, f"Registration failed: {reg_res.text}"
    print("User registered successfully.")

    print("\n--- 2. Verify login with old password works initially ---")
    login_old_res = client.post("/api/auth/login", json={
        "email": test_email,
        "password": old_password
    })
    assert login_old_res.status_code == 200, f"Initial login failed: {login_old_res.text}"
    token_old = login_old_res.json().get("token")
    assert token_old is not None
    print(f"Initial login succeeded. Token received: {token_old[:10]}...")

    print("\n--- 3. Trigger Forgot Password ---")
    forgot_res = client.post("/api/auth/forgot-password", json={
        "email": test_email
    })
    assert forgot_res.status_code == 200, f"Forgot password failed: {forgot_res.text}"
    forgot_data = forgot_res.json()
    print("Forgot password response:", forgot_data)

    # In dev mode without SMTP, dev_reset_token is provided
    # Or fetch token from DB
    reset_tok = forgot_data.get("dev_reset_token")
    if not reset_tok:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT pr.token FROM password_resets pr
            JOIN users u ON pr.user_id = u.id
            WHERE u.email = ? AND pr.used = 0
            ORDER BY pr.created_at DESC LIMIT 1
        """, (test_email,))
        row = cursor.fetchone()
        conn.close()
        assert row is not None, "No password reset token found in DB"
        # token stored in db is hash or raw depending on implementation
        # let's verify via verify_reset_token endpoint if raw was returned
        reset_tok = row["token"]

    print("\n--- 4. Verify the Reset Token ---")
    # If reset_tok was raw_token, verify_reset_token will return valid=True
    verify_res = client.get(f"/api/auth/verify-reset-token?token={reset_tok}")
    assert verify_res.status_code == 200
    v_data = verify_res.json()
    print("Token verification result:", v_data)
    assert v_data.get("valid") is True, f"Token was not valid: {v_data}"
    assert v_data.get("email").lower() == test_email.lower()

    print("\n--- 5. Reset Password to NEW Password ---")
    reset_res = client.post("/api/auth/reset-password", json={
        "token": reset_tok,
        "new_password": new_password
    })
    assert reset_res.status_code == 200, f"Reset password failed: {reset_res.text}"
    print("Reset response:", reset_res.json())

    print("\n--- 6. Verify OLD password CANNOT be used to log in (MUST return 401) ---")
    attempt_old_res = client.post("/api/auth/login", json={
        "email": test_email,
        "password": old_password
    })
    assert attempt_old_res.status_code == 401, f"Expected 401 for old password, got {attempt_old_res.status_code}"
    print("PASS: Old password rejected with 401 Unauthorized:", attempt_old_res.json().get("detail"))

    print("\n--- 7. Verify NEW password CAN log in (MUST return 200) ---")
    attempt_new_res = client.post("/api/auth/login", json={
        "email": test_email,
        "password": new_password
    })
    assert attempt_new_res.status_code == 200, f"Expected 200 for new password, got {attempt_new_res.status_code}"
    token_new = attempt_new_res.json().get("token")
    assert token_new is not None
    print(f"PASS: New password login succeeded. New token received: {token_new[:10]}...")

    print("\n--- 8. Verify reset token CANNOT be reused ---")
    reuse_res = client.post("/api/auth/reset-password", json={
        "token": reset_tok,
        "new_password": "YetAnotherPassword999!"
    })
    assert reuse_res.status_code == 400, f"Expected 400 for reused token, got {reuse_res.status_code}"
    print("PASS: Reused reset token rejected with 400 Bad Request:", reuse_res.json().get("detail"))

    print("\n=======================================================")
    print("ALL FORGOT & RESET PASSWORD ACCEPTANCE TESTS PASSED!")
    print("=======================================================\n")

if __name__ == "__main__":
    test_forgot_and_reset_password_flow()
