import os
import sys
import ssl
import time
import glob
import smtplib
import traceback
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

# ================= CONFIGURATION =================
ERP_URL = "https://cloud01-in.ivydms.com/web/DMS/Welcome#"
ERP_USER = os.environ["ERP_USER"]
ERP_PASS = os.environ["ERP_PASS"]

# 0 = Today (IST)
DAYS_BACK = 0

DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ira_downloads")

# Outgoing Email Settings
SMTP_SERVER = "mail.sabari.org"
SMTP_PORT = 587
SENDER_EMAIL = os.environ["SENDER_EMAIL"]
SENDER_PASSWORD = os.environ["SENDER_PASSWORD"]

# Add all recipient email IDs here (separated by commas)
RECIPIENT_EMAILS = [
    "anoopsue@sabari.org",
    # "second@sabari.org",
    # "third@gmail.com",
]

# Optional CC recipients (leave empty [] if not needed)
CC_EMAILS = []
# =================================================

IST = timezone(timedelta(hours=5, minutes=30))


def setup_download_dir():
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    for f in glob.glob(os.path.join(DOWNLOAD_DIR, "*")):
        try:
            os.remove(f)
        except OSError:
            pass


def get_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")

    prefs = {
        "download.default_directory": DOWNLOAD_DIR,
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "safebrowsing.enabled": True,
    }
    options.add_experimental_option("prefs", prefs)

    driver = webdriver.Chrome(options=options)
    # Guarantee headless Chrome allows file downloads to DOWNLOAD_DIR
    driver.execute_cdp_cmd(
        "Page.setDownloadBehavior",
        {"behavior": "allow", "downloadPath": DOWNLOAD_DIR},
    )
    return driver


def wait_for_download(prev_count, timeout=40):
    end_time = time.time() + timeout
    while time.time() < end_time:
        files = [
            f for f in os.listdir(DOWNLOAD_DIR)
            if not f.endswith(".crdownload") and not f.endswith(".tmp")
        ]
        if len(files) > prev_count:
            time.sleep(1.5)
            return True
        time.sleep(0.5)
    return False


def switch_to_ira_frame(driver, timeout=25):
    end_time = time.time() + timeout
    while time.time() < end_time:
        driver.switch_to.default_content()
        if driver.find_elements(By.ID, "FromDate"):
            return True

        for frame in driver.find_elements(By.TAG_NAME, "iframe"):
            try:
                driver.switch_to.default_content()
                driver.switch_to.frame(frame)
                if driver.find_elements(By.ID, "FromDate"):
                    return True
            except Exception:
                continue
        time.sleep(0.5)
    return False


def send_email_with_attachments(file_paths, report_date):
    msg = EmailMessage()
    msg["Subject"] = f"IRA Report - {report_date}"
    msg["From"] = SENDER_EMAIL
    msg["To"] = ", ".join(RECIPIENT_EMAILS)
    if CC_EMAILS:
        msg["Cc"] = ", ".join(CC_EMAILS)

    msg.set_content("Please find attached the (IRA) report-NKA")

    for path in file_paths:
        filename = os.path.basename(path)
        with open(path, "rb") as f:
            file_data = f.read()
        msg.add_attachment(
            file_data,
            maintype="application",
            subtype="octet-stream",
            filename=filename,
        )

    all_recipients = RECIPIENT_EMAILS + CC_EMAILS

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=context)
        smtp.ehlo()
        smtp.login(SENDER_EMAIL, SENDER_PASSWORD)
        smtp.send_message(msg, to_addrs=all_recipients)

    print(f"Email sent successfully to: {', '.join(all_recipients)}")


def main():
    setup_download_dir()
    driver = get_driver()
    wait = WebDriverWait(driver, 30)
    target_date_str = (datetime.now(IST) - timedelta(days=DAYS_BACK)).strftime("%d-%b-%Y")

    try:
        print("1. Opening Ivy DMS...")
        driver.get(ERP_URL)

        print("2. Logging in...")
        user_input = wait.until(EC.presence_of_element_located((By.ID, "UserName")))
        pass_input = driver.find_element(By.ID, "Password")
        user_input.clear()
        user_input.send_keys(ERP_USER)
        pass_input.clear()
        pass_input.send_keys(ERP_PASS)

        login_btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit'], input[type='submit'], #Login")
        login_btn.click()

        print("3. Navigating to IRA View...")
        menu_search = wait.until(EC.element_to_be_clickable((By.ID, "MenuSearchBox")))
        menu_search.click()
        menu_search.clear()
        menu_search.send_keys("IRA View")
        time.sleep(1.5)

        wait.until(
            lambda d: any(
                el.is_displayed() and "IRA View" in el.text
                for el in d.find_elements(By.CSS_SELECTOR, "ul.ui-autocomplete li.ui-menu-item")
            )
        )

        clicked = False
        for item in driver.find_elements(By.CSS_SELECTOR, "ul.ui-autocomplete li.ui-menu-item"):
            if item.is_displayed() and "IRA View" in item.text and "Transactions" in item.text:
                ActionChains(driver).move_to_element(item).click().perform()
                clicked = True
                break

        if not clicked:
            menu_search.send_keys(Keys.ARROW_DOWN)
            time.sleep(0.3)
            menu_search.send_keys(Keys.ENTER)

        print("4. Switching to IRA View frame...")
        if not switch_to_ira_frame(driver, timeout=25):
            raise TimeoutException("Could not find #FromDate inside IRA View iframe.")

        time.sleep(2)

        print(f"5. Setting FromDate and ToDate to {target_date_str}...")
        driver.execute_script(
            """
            $("#FromDate").datepicker('setDate', arguments[0]);
            $("#ToDate").datepicker('setDate', arguments[0]);
            """,
            target_date_str,
        )

        print(f"6. Searching for records on {target_date_str}...")
        search_btn = wait.until(
            EC.element_to_be_clickable((By.XPATH, "//a[contains(@onclick, 'fnSearch()')]"))
        )
        search_btn.click()

        time.sleep(3)
        try:
            wait.until(EC.invisibility_of_element_located((By.ID, "loader-wrapper")))
        except TimeoutException:
            pass

        rows = driver.find_elements(By.CSS_SELECTOR, "#__iraViewGrid tbody.grid-data-container tr")
        if not rows:
            print(f"No IRA records found for {target_date_str}. Nothing to download or email.")
            return

        print(f"Found {len(rows)} record(s) for {target_date_str}. Starting downloads...")

        for idx in range(len(rows)):
            view_icons = driver.find_elements(
                By.CSS_SELECTOR, "#__iraViewGrid tbody.grid-data-container tr .fa-eye"
            )
            if idx >= len(view_icons):
                break

            print(f"   -> Opening record {idx + 1}...")
            driver.execute_script("arguments[0].click();", view_icons[idx])

            download_btn = wait.until(EC.element_to_be_clickable((By.ID, "btnPattern")))

            prev_file_count = len([
                f for f in os.listdir(DOWNLOAD_DIR)
                if not f.endswith(".crdownload") and not f.endswith(".tmp")
            ])

            download_btn.click()
            print(f"   -> Waiting for download {idx + 1} to complete...")
            if wait_for_download(prev_file_count):
                print(f"   -> Download {idx + 1} completed.")
            else:
                print(f"   -> Warning: Download {idx + 1} timed out.")

            try:
                close_btn = driver.find_element(By.CSS_SELECTOR, "#DetailPopup .close, .modal.in .close")
                driver.execute_script("arguments[0].click();", close_btn)
                time.sleep(1)
            except Exception:
                driver.execute_script("$('#DetailPopup').modal('hide');")
                time.sleep(1)

        downloaded_files = [
            os.path.join(DOWNLOAD_DIR, f)
            for f in os.listdir(DOWNLOAD_DIR)
            if not f.endswith(".crdownload") and not f.endswith(".tmp")
        ]

        if downloaded_files:
            print(f"9. Sending {len(downloaded_files)} file(s) via email...")
            send_email_with_attachments(downloaded_files, target_date_str)
        else:
            print("No files were downloaded. Skipping email.")

    except Exception:
        print("Error occurred:")
        traceback.print_exc()
        sys.exit(1)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
