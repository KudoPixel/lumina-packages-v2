package org.lumina.validation;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Bundle;
import android.util.Base64;
import org.json.JSONArray;
import org.json.JSONObject;

import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.zip.GZIPInputStream;
import javax.net.ssl.HttpsURLConnection;

public final class Runner extends Instrumentation {
    private Bundle arguments;
    private File root, prefix, home, tmp;
    private final StringBuilder log = new StringBuilder();

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        arguments = args;
        start();
    }

    @Override public void onStart() {
        JSONObject result = new JSONObject();
        String status = "error";
        try {
            JSONObject request = new JSONObject(new String(Base64.decode(
                    arguments.getString("request"), Base64.DEFAULT), StandardCharsets.UTF_8));
            root = getTargetContext().getFilesDir();
            prefix = directory("p");
            home = directory("h");
            tmp = directory("t");
            log.append("uid=").append(android.os.Process.myUid()).append(" prefix=").append(prefix).append('\n');
            File archive = download(request.getJSONObject("bootstrap"), root);
            extract(archive);
            if (!archive.delete()) throw new IOException("Cannot remove bootstrap archive");
            status = validate(request);
        } catch (Throwable failure) {
            log.append(failure).append('\n');
        }
        try {
            result.put("status", status);
            result.put("detail", log.toString());
            Bundle response = new Bundle();
            response.putString("payload", Base64.encodeToString(
                    result.toString().getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP));
            finish(Activity.RESULT_OK, response);
        } catch (Exception failure) {
            finish(Activity.RESULT_CANCELED, new Bundle());
        }
    }

    private File directory(String name) throws IOException {
        File dir = new File(root, name);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create " + dir);
        return dir;
    }

    private static File fixtureFile(File home, String name) throws IOException {
        if (!name.matches("[a-zA-Z0-9][a-zA-Z0-9._-]*(/[a-zA-Z0-9][a-zA-Z0-9._-]*)*"))
            throw new IllegalArgumentException("Invalid fixture path: " + name);
        File base = home.getCanonicalFile();
        File file = new File(base, name);
        if (!file.getCanonicalFile().equals(file))
            throw new IllegalArgumentException("Invalid fixture path: " + name);
        File parent = file.getParentFile();
        if (!parent.isDirectory() && !parent.mkdirs())
            throw new IOException("Cannot create fixture directory: " + parent);
        return file;
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buffer = new byte[65536];
        for (int n; (n = in.read(buffer)) != -1;) out.write(buffer, 0, n);
    }

    private static String hex(byte[] bytes) {
        StringBuilder value = new StringBuilder();
        for (byte b : bytes) value.append(String.format(Locale.ROOT, "%02x", b & 255));
        return value.toString();
    }

    private File download(JSONObject asset, File dir) throws Exception {
        String name = asset.getString("name");
        if (!name.matches("[a-zA-Z0-9][a-zA-Z0-9._+@-]*")) throw new IOException("Invalid asset name");
        URL url = new URL(asset.getString("url"));
        if (!"https".equals(url.getProtocol()) || !"github.com".equals(url.getHost()))
            throw new IOException("Invalid release URL");
        File file = new File(dir, name);
        HttpsURLConnection connection = (HttpsURLConnection) url.openConnection();
        connection.setConnectTimeout(30000);
        connection.setReadTimeout(30000);
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        long size = 0;
        try {
            if (connection.getResponseCode() != 200) throw new IOException("Download HTTP " + connection.getResponseCode());
            try (InputStream in = connection.getInputStream(); OutputStream out = new FileOutputStream(file)) {
                byte[] buffer = new byte[65536];
                for (int n; (n = in.read(buffer)) != -1;) {
                    size += n;
                    if (size > asset.getLong("size")) throw new IOException("Asset exceeds expected size");
                    digest.update(buffer, 0, n);
                    out.write(buffer, 0, n);
                }
            }
        } finally {
            connection.disconnect();
        }
        if (size != asset.getLong("size") || !hex(digest.digest()).equals(asset.getString("sha256")))
            throw new IOException("Asset verification failed: " + name);
        return file;
    }

    private void extract(File archive) throws Exception {
        File errors = new File(tmp, "tar.log");
        Process process = new ProcessBuilder("/system/bin/tar", "--no-same-owner", "-xf", "-", "-C",
                prefix.getAbsolutePath()).redirectErrorStream(true).redirectOutput(errors).start();
        try {
            try (InputStream in = new GZIPInputStream(new FileInputStream(archive));
                 OutputStream out = process.getOutputStream()) {
                copy(in, out);
            }
            if (!process.waitFor(120, TimeUnit.SECONDS) || process.exitValue() != 0)
                throw new IOException("Bootstrap extraction failed: " + read(errors));
        } finally {
            if (process.isAlive()) process.destroyForcibly();
        }
    }

    private static String read(File file) throws IOException {
        try (InputStream in = new FileInputStream(file); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            copy(in, out);
            return new String(out.toByteArray(), StandardCharsets.UTF_8).trim();
        }
    }

    private static final class Output {
        final int code;
        final String stdout;
        Output(int code, String stdout) { this.code = code; this.stdout = stdout; }
    }

    private String resolveExecutable(String executable, String path) throws IOException {
        File file = new File(executable);
        if (file.isAbsolute()) return executable;
        if (executable.contains("/"))
            return new File(home, executable).getAbsolutePath();

        for (String entry : path.split(File.pathSeparator, -1)) {
            File directory = new File(entry);
            if (!directory.isAbsolute()) directory = new File(home, entry);
            File candidate = new File(directory, executable);
            if (candidate.isFile() && candidate.canExecute())
                return candidate.getAbsolutePath();
        }
        throw new IOException("Executable not found in PATH: " + executable + " (PATH=" + path + ")");
    }

    private Output command(List<String> args, int timeout) throws Exception {
        String path = new File(prefix, "bin") + ":/system/bin";
        List<String> actual = new ArrayList<>(args);
        actual.set(0, resolveExecutable(actual.get(0), path));
        File stdout = new File(tmp, "stdout"), stderr = new File(tmp, "stderr");
        ProcessBuilder builder = new ProcessBuilder(actual).directory(home)
                .redirectOutput(stdout).redirectError(stderr);
        Map<String, String> env = builder.environment();
        env.put("PATH", path);
        env.put("HOME", home.getAbsolutePath());
        env.put("TMPDIR", tmp.getAbsolutePath());
        env.put("LUMINA_ROOT", prefix.getAbsolutePath());
        Process process = builder.start();
        process.getOutputStream().close();
        if (!process.waitFor(timeout, TimeUnit.SECONDS)) {
            process.destroyForcibly();
            process.waitFor(5, TimeUnit.SECONDS);
            log.append("Timed out: ").append(args).append('\n');
            return new Output(124, "");
        }
        String out = read(stdout), err = read(stderr);
        log.append(args).append(" exit=").append(process.exitValue()).append('\n')
                .append(out).append('\n').append(err).append('\n');
        return new Output(process.exitValue(), out);
    }

    private Output command(String... args) throws Exception {
        return command(Arrays.asList(args), 60);
    }

    private void diagnose() {
        String keyring = new File(prefix, "etc/pacman.d/gnupg").getAbsolutePath();
        for (String[] args : new String[][] {
                {"gpgconf", "--homedir", keyring, "--list-dirs"},
                {"gpg-agent", "--version"},
                {"gpg-connect-agent", "--homedir", keyring, "/bye"}}) {
            try { command(Arrays.asList(args), 20); }
            catch (Exception failure) { log.append(failure).append('\n'); }
        }
    }

    private boolean installed(JSONObject expected) throws Exception {
        Output query = command("pacman", "-Q");
        if (query.code != 0) {
            diagnose();
            return false;
        }
        Map<String, String> actual = new HashMap<>();
        for (String line : query.stdout.split("\n")) {
            String[] fields = line.split("\\s+", 2);
            if (fields.length != 2) return false;
            actual.put(fields[0], fields[1]);
        }
        if (actual.size() != expected.length()) return false;
        for (Iterator<String> names = expected.keys(); names.hasNext();) {
            String name = names.next();
            if (!expected.getString(name).equals(actual.get(name))) return false;
        }
        return true;
    }

    private boolean probe(JSONObject check) throws Exception {
        if (check.isNull("path")) {
            log.append("No package-owned file matches ").append(check.getString("pattern")).append('\n');
            return false;
        }
        String path = check.getString("path");
        File file = new File(prefix, path);
        if (!file.isFile() || file.length() == 0 ||
                !file.getCanonicalPath().startsWith(prefix.getCanonicalPath() + "/")) {
            log.append("Missing or invalid payload: ").append(path).append('\n');
            return false;
        }
        String kind = check.getString("kind");
        if ("library".equals(kind) && !path.endsWith(".a")) {
            try {
                System.load(file.getAbsolutePath());
            } catch (UnsatisfiedLinkError failure) {
                log.append("Library load failed: ").append(failure).append('\n');
                return false;
            }
        } else if ("archive".equals(kind) || ("library".equals(kind) && path.endsWith(".a"))) {
            byte[] magic = new byte[8];
            try (DataInputStream in = new DataInputStream(new FileInputStream(file))) {
                in.readFully(magic);
            }
            if (!Arrays.equals(magic, "!<arch>\n".getBytes(StandardCharsets.US_ASCII))) {
                log.append("Invalid archive header: ").append(path).append('\n');
                return false;
            }
        } else if (!"file".equals(kind)) {
            throw new IllegalArgumentException("Unknown probe: " + kind);
        }
        log.append(kind).append(": ").append(path).append(" OK\n");
        return true;
    }

    private String validate(JSONObject request) throws Exception {
        if (!installed(request.getJSONObject("baseline"))) {
            log.append("Bootstrap package database check failed\n");
            return "failed";
        }
        File conf = new File(prefix, "etc/pacman.conf");
        String config = read(conf);
        config = config.replace("LocalFileSigLevel = Optional", "LocalFileSigLevel = Required")
                .replace("SigLevel = Required DatabaseOptional", "SigLevel = Required DatabaseRequired");
        try (OutputStream out = new FileOutputStream(conf)) {
            out.write((config + "\n").getBytes(StandardCharsets.UTF_8));
        }
        JSONArray files = request.getJSONArray("files");
        File packages = directory("packages");
        List<String> install = new ArrayList<>(Arrays.asList("pacman", "-U", "--noconfirm"));
        for (int i = 0; i < files.length(); i++) {
            JSONObject entry = files.getJSONObject(i);
            File pkg = download(entry.getJSONObject("archive"), packages);
            download(entry.getJSONObject("signature"), packages);
            install.add(pkg.getAbsolutePath());
        }
        if (install.size() > 3 && command(install, 240).code != 0) {
            diagnose();
            return "failed";
        }
        if (!installed(request.getJSONObject("installed"))) return "failed";
        if (!request.isNull("probe") && !probe(request.getJSONObject("probe"))) return "failed";
        JSONObject fixtures = request.getJSONObject("fixtures");
        for (Iterator<String> names = fixtures.keys(); names.hasNext();) {
            String name = names.next();
            File file = fixtureFile(home, name);
            try (OutputStream out = new FileOutputStream(file)) {
                out.write(fixtures.getString(name).getBytes(StandardCharsets.UTF_8));
            }
        }
        JSONArray tests = request.getJSONArray("commands");
        for (int i = 0; i < tests.length(); i++) {
            JSONObject test = tests.getJSONObject(i);
            JSONArray argv = test.getJSONArray("command");
            List<String> args = new ArrayList<>();
            for (int j = 0; j < argv.length(); j++) args.add(argv.getString(j));
            Output output = command(args, test.optInt("timeout", 60));
            if (output.code != test.optInt("exit_code", 0) ||
                    (test.has("stdout") && !test.getString("stdout").equals(output.stdout))) {
                if ("pacman".equals(args.get(0))) diagnose();
                return "failed";
            }
        }
        return "passed";
    }
}
