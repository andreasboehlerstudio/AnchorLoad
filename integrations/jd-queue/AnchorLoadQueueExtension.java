package org.jdownloader.extensions.anchorload;

import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.*;
import java.util.concurrent.*;
import jd.plugins.AddonPanel;
import jd.plugins.ExtensionConfigInterface;
import org.appwork.storage.JSonStorage;
import org.appwork.txtresource.TranslateInterface;
import org.appwork.utils.Application;
import org.jdownloader.api.RemoteAPIController;
import org.jdownloader.api.downloads.v2.*;
import org.jdownloader.api.linkcollector.v2.*;
import org.jdownloader.extensions.AbstractExtension;
import org.jdownloader.extensions.ExtensionConfigPanel;
import org.jdownloader.gui.IconKey;

/** Exposes local display data and two queue actions in the private JDownloader profile. */
public class AnchorLoadQueueExtension extends AbstractExtension<AnchorLoadQueueExtension.Settings, TranslateInterface> {
    public interface Settings extends ExtensionConfigInterface {}
    private static final Pattern COMMAND = Pattern.compile("[a-f0-9]{32}\\.(start|pause|queue)\\.(collector|downloads)\\.([1-9][0-9]{0,18})\\.cmd");
    private static final Pattern LINK_LIST = Pattern.compile("([a-f0-9]{32})\\.links");
    private ScheduledExecutorService executor;
    private Path bridge;
    private String previous = "";

    @Override public boolean isHeadlessRunnable() { return true; }
    @Override public boolean isDefaultEnabled() { return true; }
    @Override public String getDescription() { return "Verbindet die Hoster-Warteschlange mit AnchorLoad."; }
    @Override public String getIconKey() { return IconKey.ICON_DOWNLOAD; }
    @Override public boolean hasConfigPanel() { return false; }
    @Override public ExtensionConfigPanel<?> getConfigPanel() { return null; }
    @Override public AddonPanel<AnchorLoadQueueExtension> getGUI() { return null; }
    @Override protected void initExtension() { setTitle("AnchorLoad"); }

    @Override protected void start() {
        bridge = Application.getResource("cfg/anchorload-queue").toPath();
        executor = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread worker = new Thread(r, "AnchorLoad queue");
            worker.setDaemon(true);
            return worker;
        });
        executor.scheduleWithFixedDelay(() -> {
            try { refresh(); } catch (Exception problem) { logger.log(problem); }
        }, 1, 2, TimeUnit.SECONDS);
    }

    @Override protected void stop() {
        if (executor != null) executor.shutdownNow();
    }

    private void refresh() throws Exception {
        RemoteAPIController api = RemoteAPIController.getInstance();
        DownloadsAPIV2Impl downloads = api.getDownloadsAPIV2();
        LinkCollectorAPIImplV2 collector = api.getLinkcollector();
        if (downloads == null || collector == null) return;
        Files.createDirectories(bridge);
        collectLinks(collector);
        try (DirectoryStream<Path> files = Files.newDirectoryStream(bridge, "*.cmd")) {
            for (Path command : files) {
                Matcher fields = COMMAND.matcher(command.getFileName().toString());
                if (!fields.matches()) continue;
                try {
                    if (Math.abs(System.currentTimeMillis() - Files.getLastModifiedTime(command).toMillis()) < 30000) {
                        boolean start = "start".equals(fields.group(1));
                        boolean queue = "queue".equals(fields.group(1));
                        long[] ids = {Long.parseLong(fields.group(3))};
                        if ("collector".equals(fields.group(2))) {
                            collector.setEnabled(start, ids, null);
                            if (start || queue) collector.moveToDownloadlist(ids, null);
                        } else if (!queue) {
                            downloads.setEnabled(start, ids, null);
                            if (start) {
                                downloads.resumeLinks(ids, null);
                                downloads.forceDownload(ids, null);
                            }
                        }
                    }
                } catch (Exception problem) {
                    logger.log(problem);
                    Files.writeString(bridge.resolve("last-error"), command.getFileName().toString(), StandardCharsets.US_ASCII);
                } finally {
                    Files.deleteIfExists(command);
                }
            }
        }
        List<Map<String,Object>> rows = new ArrayList<>();
        LinkQueryStorable query = new LinkQueryStorable();
        query.setMaxResults(-1); query.setBytesLoaded(true); query.setBytesTotal(true); query.setSpeed(true);
        query.setStatus(true); query.setEnabled(true); query.setHost(true); query.setFinished(true); query.setRunning(true);
        for (DownloadLinkAPIStorableV2 link : downloads.queryLinks(query)) {
            String status = link.isFinished() ? "Fertig" : !link.isEnabled() ? "Deaktiviert" :
                link.isRunning() ? "Lädt" : "Wartet";
            if (!link.isFinished() && link.isEnabled() && link.getStatus() != null && !link.getStatus().isEmpty())
                status = link.getStatus();
            rows.add(row("downloads", link.getUuid(), link.getName(), link.getHost(), status,
                link.getBytesLoaded(), link.getBytesTotal(), link.getSpeed()));
        }
        CrawledLinkQueryStorable captured = new CrawledLinkQueryStorable();
        captured.setMaxResults(-1); captured.setBytesTotal(true); captured.setHost(true);
        captured.setAvailability(true); captured.setEnabled(true);
        for (CrawledLinkAPIStorableV2 link : collector.queryLinks(captured)) {
            String status = !link.isEnabled() ? "Deaktiviert" : "OFFLINE".equalsIgnoreCase(String.valueOf(link.getAvailability())) ?
                "Offline" : "Linksammler";
            rows.add(row("collector", link.getUuid(), link.getName(), link.getHost(), status, 0, link.getBytesTotal(), 0));
        }
        String json = JSonStorage.serializeToJson(rows);
        Path target = bridge.resolve("queue.json");
        if (!json.equals(previous) || !Files.exists(target)) {
            Path stage = bridge.resolve("queue.tmp");
            Files.writeString(stage, json, StandardCharsets.UTF_8);
            Files.move(stage, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            previous = json;
        }
        Files.writeString(bridge.resolve("heartbeat"), "", StandardCharsets.UTF_8);
    }

    private void collectLinks(LinkCollectorAPIImplV2 collector) throws Exception {
        try (DirectoryStream<Path> files = Files.newDirectoryStream(bridge, "*.links")) {
            for (Path message : files) {
                Matcher fields = LINK_LIST.matcher(message.getFileName().toString());
                if (!fields.matches()) continue;
                Path receipt = bridge.resolve(fields.group(1) + ".reply");
                boolean accepted = false;
                try {
                    if (Math.abs(System.currentTimeMillis() - Files.getLastModifiedTime(message).toMillis()) < 30000
                        && Files.size(message) <= 1024 * 1024) {
                        AddLinksQueryStorable query = new AddLinksQueryStorable();
                        query.setLinks(Files.readString(message, StandardCharsets.UTF_8));
                        query.setAutostart(false);
                        query.setOverwritePackagizerRules(true);
                        accepted = collector.addLinks(query) != null;
                    }
                } catch (Exception problem) {
                    logger.log(problem);
                } finally {
                    Path staging = bridge.resolve(fields.group(1) + ".result");
                    Files.writeString(staging, accepted ? "accepted" : "rejected", StandardCharsets.US_ASCII);
                    Files.move(staging, receipt, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                    Files.deleteIfExists(message);
                }
            }
        }
    }

    private static Map<String,Object> row(String list, long id, String name, String host, String status,
                                           long received, long total, long speed) {
        Map<String,Object> row = new LinkedHashMap<>();
        row.put("id", String.valueOf(id)); row.put("list", list); row.put("name", name); row.put("host", host);
        row.put("status", status); row.put("received", received); row.put("total", total); row.put("speed", speed);
        return row;
    }
}
