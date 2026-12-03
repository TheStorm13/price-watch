use std::{
    fs::{self, File, OpenOptions},
    io,
    os::{fd::AsRawFd, unix::fs::OpenOptionsExt},
    path::{Path, PathBuf},
};

pub(crate) const AUTOSTART_NAME: &str = "price-watch";

// This order matters: when the newer entry disables autostart, remove the
// older one first so an interrupted cleanup cannot turn autostart back on.
const LEGACY_NAMES: [&str; 2] = ["Price Watch", "Price watch"];

pub(crate) struct InstanceLock {
    _file: File,
}

pub(crate) fn lock_instance(dir: &Path) -> io::Result<Option<InstanceLock>> {
    fs::create_dir_all(dir)?;
    let lock = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(dir.join("instance.lock"))?;
    if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        return Ok(Some(InstanceLock { _file: lock }));
    }
    let error = io::Error::last_os_error();
    if error.kind() == io::ErrorKind::WouldBlock {
        return Ok(None);
    }
    Err(error)
}

fn legacy_entry(dir: &Path, name: &str) -> io::Result<Option<(PathBuf, bool)>> {
    let path = dir.join(format!("{name}.desktop"));
    match fs::symlink_metadata(&path) {
        Ok(metadata) if metadata.is_file() => {}
        Ok(_) => return Ok(None),
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error),
    }
    let contents = fs::read_to_string(&path)?;
    let generated_comment = format!("Comment={name} startup script");
    if !contents.lines().any(|line| line == generated_comment)
        || !contents
            .lines()
            .any(|line| line.starts_with("Exec=") && line.ends_with(" --background"))
    {
        return Ok(None);
    }
    let enabled = !contents.lines().map(str::trim).any(|line| {
        line.eq_ignore_ascii_case("Hidden=true")
            || line.eq_ignore_ascii_case("X-GNOME-Autostart-enabled=false")
    });
    Ok(Some((path, enabled)))
}

pub(crate) fn migrate_autostart(dir: &Path) -> io::Result<()> {
    let [older, newer] = LEGACY_NAMES.map(|name| legacy_entry(dir, name));
    let legacy = [older?, newer?];
    let Some((latest, enabled)) = legacy.iter().flatten().next_back() else {
        return Ok(());
    };
    let canonical = dir.join(format!("{AUTOSTART_NAME}.desktop"));
    match fs::symlink_metadata(&canonical) {
        Ok(metadata) if metadata.is_file() => {}
        Ok(_) => {
            return Err(io::Error::new(
                io::ErrorKind::AlreadyExists,
                format!("Путь {} занят", canonical.display()),
            ));
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            if *enabled {
                // Publish the complete entry without overwriting an existing file.
                fs::hard_link(latest, canonical)?;
            }
        }
        Err(error) => return Err(error),
    }
    for (path, _) in legacy.into_iter().flatten() {
        match fs::remove_file(path) {
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            Err(error) => return Err(error),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        io::{BufRead, BufReader},
        process::{Command, Stdio},
    };

    struct TestDir(PathBuf);

    impl TestDir {
        fn new(name: &str) -> Self {
            let path =
                std::env::temp_dir().join(format!("price-watch-{name}-{}", std::process::id()));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for TestDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn write_entry(dir: &Path, name: &str, executable: &str, extra: &str) -> String {
        let contents = format!(
            "[Desktop Entry]\nName={name}\nComment={name} startup script\nExec={executable} --background\n{extra}"
        );
        fs::write(dir.join(format!("{name}.desktop")), &contents).unwrap();
        contents
    }

    #[test]
    fn migrates_known_names_to_one_entry_and_preserves_the_launch_command() {
        let dir = TestDir::new("autostart-migration");
        let canonical = dir.0.join("price-watch.desktop");
        migrate_autostart(&dir.0).unwrap();
        assert!(!canonical.exists());

        for names in [&LEGACY_NAMES[..1], &LEGACY_NAMES[1..], &LEGACY_NAMES[..]] {
            let mut expected = String::new();
            for (index, &name) in names.iter().enumerate() {
                expected = write_entry(
                    &dir.0,
                    name,
                    &format!("/opt/version-{index}/price-watch"),
                    "",
                );
            }
            migrate_autostart(&dir.0).unwrap();
            assert_eq!(fs::read_to_string(&canonical).unwrap(), expected);
            assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
            migrate_autostart(&dir.0).unwrap();
            assert_eq!(fs::read_to_string(&canonical).unwrap(), expected);

            fs::remove_file(&canonical).unwrap();
            migrate_autostart(&dir.0).unwrap();
            assert!(!canonical.exists());
        }
    }

    #[test]
    fn respects_disabled_newer_entry_and_preserves_unrelated_files() {
        let dir = TestDir::new("autostart-disabled");
        let unrelated = dir.0.join("other.desktop");
        fs::write(&unrelated, "[Desktop Entry]\nExec=/usr/bin/other").unwrap();
        for disabled in ["Hidden=true", "X-GNOME-Autostart-enabled=false"] {
            write_entry(&dir.0, LEGACY_NAMES[0], "/usr/bin/price-watch", "");
            write_entry(&dir.0, LEGACY_NAMES[1], "/usr/bin/price-watch", disabled);
            migrate_autostart(&dir.0).unwrap();
            assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
            assert!(unrelated.exists());
        }

        let same_name = dir.0.join("Price watch.desktop");
        let custom = "[Desktop Entry]\nName=Price watch\nExec=/usr/bin/other --background";
        fs::write(&same_name, custom).unwrap();
        migrate_autostart(&dir.0).unwrap();
        assert_eq!(fs::read_to_string(same_name).unwrap(), custom);
    }

    #[test]
    fn leaves_legacy_entry_on_registration_error_and_prefers_existing_registration() {
        let dir = TestDir::new("autostart-conflict");
        let canonical = dir.0.join("price-watch.desktop");
        let legacy = dir.0.join("Price Watch.desktop");
        write_entry(&dir.0, LEGACY_NAMES[0], "/usr/bin/price-watch", "");
        fs::create_dir(&canonical).unwrap();
        assert!(migrate_autostart(&dir.0).is_err());
        assert!(legacy.is_file());

        fs::remove_dir(&canonical).unwrap();
        let expected = write_entry(&dir.0, AUTOSTART_NAME, "/opt/price-watch", "");
        migrate_autostart(&dir.0).unwrap();
        assert_eq!(fs::read_to_string(&canonical).unwrap(), expected);
        assert!(!legacy.exists());
    }

    #[test]
    fn excludes_other_processes_until_the_owner_releases_the_lock() {
        const CHILD_LOCK_DIR: &str = "PRICE_WATCH_TEST_INSTANCE_LOCK_DIR";
        if let Some(dir) = std::env::var_os(CHILD_LOCK_DIR) {
            let _lock = lock_instance(Path::new(&dir)).unwrap().unwrap();
            println!("instance lock acquired");
            let mut line = String::new();
            std::io::stdin().read_line(&mut line).unwrap();
            // The OS must release the lock even when destructors do not run.
            std::process::exit(0);
        }

        let dir = TestDir::new("instance-lock");
        let mut owner = Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "linux_startup::tests::excludes_other_processes_until_the_owner_releases_the_lock",
                "--nocapture",
            ])
            .env(CHILD_LOCK_DIR, &dir.0)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let acquired = BufReader::new(owner.stdout.take().unwrap())
            .lines()
            .any(|line| line.unwrap() == "instance lock acquired");
        let other_instance = lock_instance(&dir.0);
        drop(owner.stdin.take());
        assert!(owner.wait().unwrap().success());
        assert!(acquired);
        assert!(other_instance.unwrap().is_none());
        assert!(lock_instance(&dir.0).unwrap().is_some());
    }
}
