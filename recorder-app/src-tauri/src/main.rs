// Title Agent Kit — recorder shell.
//
// The window is the instructions panel; the capture engine is `scripts/capture_daemon.py`
// talking to a visible Chrome over the DevTools Protocol. This binary finds the kit,
// starts the daemon on 127.0.0.1, waits for it to answer, then shows its UI. On exit
// the daemon is told to stop.

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::time::{Duration, Instant};

const PORT: u16 = 8766;

fn find_kit_root() -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        candidates.extend(exe.ancestors().map(|path| path.to_path_buf()));
    }
    if let Ok(cwd) = std::env::current_dir() {
        candidates.extend(cwd.ancestors().map(|path| path.to_path_buf()));
    }
    if let Ok(root) = std::env::var("TAK_KIT_ROOT") {
        candidates.insert(0, PathBuf::from(root));
    }
    candidates
        .into_iter()
        .find(|dir| dir.join("scripts").join("capture_daemon.py").is_file())
}

fn wait_for_daemon(timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if TcpStream::connect(("127.0.0.1", PORT)).is_ok() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(120));
    }
    false
}

fn stop_daemon() {
    let _ = std::net::TcpStream::connect(("127.0.0.1", PORT))
        .map(|_| ())
        .and_then(|_| {
            use std::io::Write;
            let mut stream = TcpStream::connect(("127.0.0.1", PORT))?;
            let body = "{}";
            let request = format!(
                "POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            stream.write_all(request.as_bytes())
        });
}

fn main() {
    let mut daemon: Option<Child> = None;
    let mut ui_ready = false;

    // A second launch (or a daemon left from a previous run) should attach to the
    // running panel instead of dying on "Address already in use".
    let already_running = TcpStream::connect(("127.0.0.1", PORT)).is_ok();
    if already_running {
        ui_ready = true;
    } else if let Some(root) = find_kit_root() {
        let script = root.join("scripts").join("capture_daemon.py");
        match Command::new("python3")
            .arg(&script)
            .arg("--no-open")
            .env("TAK_NO_OPEN", "1")
            .current_dir(&root)
            .spawn()
        {
            Ok(child) => {
                daemon = Some(child);
                ui_ready = wait_for_daemon(Duration::from_secs(12));
                if !ui_ready {
                    eprintln!("recorder daemon did not answer on port {}", PORT);
                }
            }
            Err(error) => eprintln!("could not start the recorder daemon: {error}"),
        }
    } else if !already_running {
        eprintln!("could not locate the kit root (no scripts/capture_daemon.py above this binary)");
    }

    let url = format!("http://127.0.0.1:{PORT}/");
    let title = if ui_ready {
        "Title Agent Kit — Recorder"
    } else {
        "Title Agent Kit — Recorder (daemon not responding)"
    };
    tauri::Builder::default()
        .setup(move |app| {
            let parsed: tauri::Url = url.parse().expect("daemon URL");
            tauri::WebviewWindowBuilder::new(app, "main", tauri::WebviewUrl::External(parsed))
                .title(title)
                .inner_size(540.0, 900.0)
                .min_inner_size(420.0, 600.0)
                .build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build the recorder window")
        .run(|_app, _event| {})
        ;

    stop_daemon();
    if let Some(mut child) = daemon {
        let _ = child.kill();
        let _ = child.wait();
    }
}
