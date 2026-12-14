fn main() {
    let config = slint_build::CompilerConfiguration::new().with_style("fluent".into());
    slint_build::compile_with_config("ui/app.slint", config).expect("Slint UI does not compile");
    // Explorer, taskbar and the installer's shortcuts take the icon from the .exe itself
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("icons/icon.ico").set("ProductName", "Tacira").set("FileDescription", "Tacira");
        res.compile().expect("Windows resources");
    }
}
