import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv

load_dotenv()

def send_password_reset_email(to_email: str, reset_code: str):
    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASS")
    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:8000")

    reset_link = f"{frontend_url}/?reset_token={reset_code}"

    # Fallback console print if SMTP is not yet configured during local testing
    if not smtp_user or not smtp_pass or "your-email" in smtp_user:
        print(f"\n[DEV EMAIL FALLBACK] Password Reset for {to_email}")
        print(f"Reset Code: {reset_code}")
        print(f"Reset Link: {reset_link}\n")
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "JIYA & KILL AI — Password Reset Verification"
    msg["From"] = smtp_user
    msg["To"] = to_email

    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #222;">
        <h2>Password Reset Request</h2>
        <p>Use the verification code below to reset your JIYA & KILL AI password. This code expires in 15 minutes.</p>
        <div style="padding: 12px; background: #f4f4f4; font-size: 20px; font-weight: bold; letter-spacing: 2px;">
          {reset_code}
        </div>
        <p>Or click here: <a href="{reset_link}">Reset Password</a></p>
        <p>If you did not request this, ignore this email. Your existing sessions remain protected.</p>
      </body>
    </html>
    """
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, to_email, msg.as_string())
