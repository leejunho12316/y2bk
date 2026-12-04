"""EPUB 표준 검사 도구(epubcheck)를 사용자가 따로 설치하지 않아도 쓰게 한다.

epubcheck는 Java 프로그램이라 Java 실행 환경도 필요하다. 둘 다 처음 한 번만 받아 yt2bk/tools/에 둔다.
    - Java: 컴퓨터에 이미 있으면 그것을 쓴다(PATH, JAVA_HOME, 흔한 설치 위치).
            없으면 Eclipse Temurin JRE 21(무료, 약 47MB)을 받는다.
    - epubcheck: W3C 공식 배포판 5.3.0(무료, 약 32MB)을 받는다. 버전을 고정해 검사 결과가 바뀌지 않게 한다.
받기에 실패하면(인터넷 없음 등) 표준 검사만 건너뛰고 이유를 알린다. 프로그램 자체 검사는 그대로 한다.
"""
import glob
import os
import shutil
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(ROOT, "tools")
EPUBCHECK_VERSION = "5.3.0"
EPUBCHECK_URL = "https://github.com/w3c/epubcheck/releases/download/v{0}/epubcheck-{0}.zip".format(EPUBCHECK_VERSION)
JRE_URL = "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse"
JAVA_EXE = "java.exe" if os.name == "nt" else "java"


def tools_epubcheck_jar(tools_dir=TOOLS_DIR):
    path = os.path.join(tools_dir, "epubcheck-%s" % EPUBCHECK_VERSION, "epubcheck.jar")
    return path if os.path.isfile(path) else None


def java_candidates(tools_dir=TOOLS_DIR):
    """Java를 찾아볼 자리들(앞에서부터)."""
    found = [shutil.which("java")]
    if os.environ.get("JAVA_HOME"):
        found.append(os.path.join(os.environ["JAVA_HOME"], "bin", JAVA_EXE))
    found += glob.glob(os.path.join(tools_dir, "jre", "*", "bin", JAVA_EXE))           # 예전에 받아 둔 것
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if not base:
            continue
        for pattern in (r"Java\*\bin", r"Eclipse Adoptium\*\bin", r"Microsoft\jdk-*\bin", r"Zulu\*\bin",
                        r"Amazon Corretto\*\bin", r"JetBrains\*\jbr\bin", r"DBeaver\jre\bin",
                        r"Android\Android Studio\jbr\bin"):
            found += sorted(glob.glob(os.path.join(base, pattern, JAVA_EXE)), reverse=True)
    return [p for p in found if p]


def find_java(tools_dir=TOOLS_DIR):
    return next((p for p in java_candidates(tools_dir) if os.path.isfile(p)), None)


def download_zip(url, folder, name, progress):
    """url의 zip을 받아 folder에 푼다. 다 풀린 뒤에만 제자리로 옮겨, 중간에 끊겨도 망가진 파일이 남지 않게 한다."""
    os.makedirs(TOOLS_DIR, exist_ok=True)
    temp_zip = os.path.join(TOOLS_DIR, name + ".download")
    request = urllib.request.Request(url, headers={"User-Agent": "yt2bk"})
    with urllib.request.urlopen(request, timeout=60) as response, open(temp_zip, "wb") as f:
        total = int(response.headers.get("Content-Length") or 0)
        done, last = 0, -10
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            percent = done * 100 // total if total else 0
            if percent >= last + 10:
                progress("%s 받는 중… %d%%" % (name, percent))
                last = percent
    temp_folder = folder + ".part"
    shutil.rmtree(temp_folder, ignore_errors=True)
    with zipfile.ZipFile(temp_zip) as z:
        z.extractall(temp_folder)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(temp_folder, folder)
    os.remove(temp_zip)


def prepare_epubcheck(progress=lambda text: None):
    """검사에 쓸 (java, epubcheck.jar, 알림)을 돌려준다. 없으면 받는다. 못 구하면 java나 jar가 None."""
    notes = []
    # 1. epubcheck
    jar = tools_epubcheck_jar()
    if not jar:
        progress("EPUB 표준 검사 도구(epubcheck)를 처음 한 번 받습니다(약 32MB).")
        try:
            download_zip(EPUBCHECK_URL, TOOLS_DIR + os.sep + "_epubcheck", "epubcheck", progress)
            inner = os.path.join(TOOLS_DIR, "_epubcheck", "epubcheck-%s" % EPUBCHECK_VERSION)
            target = os.path.join(TOOLS_DIR, "epubcheck-%s" % EPUBCHECK_VERSION)
            shutil.rmtree(target, ignore_errors=True)
            os.replace(inner, target)
            shutil.rmtree(os.path.join(TOOLS_DIR, "_epubcheck"), ignore_errors=True)
            jar = tools_epubcheck_jar()
        except Exception as error:      # noqa: BLE001  인터넷·디스크 문제는 검사만 건너뛴다
            notes.append("epubcheck를 받지 못했습니다(%s)" % error)

    # 2. Java
    java = find_java()
    if not java and os.name == "nt":
        progress("검사 도구를 실행할 Java를 처음 한 번 받습니다(약 47MB).")
        try:
            download_zip(JRE_URL, os.path.join(TOOLS_DIR, "jre"), "Java", progress)
            java = find_java()
        except Exception as error:      # noqa: BLE001
            notes.append("Java를 받지 못했습니다(%s)" % error)
    elif not java:
        notes.append("Java가 없습니다(Java를 설치하면 표준 검사도 합니다)")
    return java, jar, "; ".join(notes)
