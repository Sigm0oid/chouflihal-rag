package app.chouflihal.ai;

import android.app.AlarmManager;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import androidx.core.app.NotificationCompat;
import java.util.Calendar;

/** Schedules and posts opt-in local daily quiz reminders. */
public class ReminderReceiver extends BroadcastReceiver {
    public static final String PREFS = "choufli_reminder";
    public static final String KEY_ENABLED = "enabled";
    public static final String KEY_HOUR = "hour";
    public static final String KEY_MINUTE = "minute";
    public static final String KEY_LAST_PLAYED = "last_played_day";
    public static final String KEY_IGNORED = "ignored_count";
    public static final String CHANNEL_ID = "daily_quiz";
    public static final int NOTIF_ID = 1001;
    public static final int REQ_ALARM = 2001;

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent != null ? intent.getAction() : null;
        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        if (!prefs.getBoolean(KEY_ENABLED, false)) return;

        if (Intent.ACTION_BOOT_COMPLETED.equals(action)) {
            scheduleNext(context, prefs.getInt(KEY_HOUR, 19), prefs.getInt(KEY_MINUTE, 0));
            return;
        }

        long today = currentDay();
        long lastPlayed = prefs.getLong(KEY_LAST_PLAYED, -1);
        if (lastPlayed == today) {
            prefs.edit().putInt(KEY_IGNORED, 0).apply();
            return;
        }

        int ignored = prefs.getInt(KEY_IGNORED, 0) + 1;
        if (ignored > 7) {
            prefs.edit().putBoolean(KEY_ENABLED, false).putInt(KEY_IGNORED, 0).apply();
            cancel(context);
            return;
        }
        prefs.edit().putInt(KEY_IGNORED, ignored).apply();

        showNotification(context);
    }

    private static long currentDay() {
        return System.currentTimeMillis() / 86_400_000L;
    }

    public static void markPlayedToday(Context context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putLong(KEY_LAST_PLAYED, currentDay())
                .putInt(KEY_IGNORED, 0)
                .apply();
    }

    public static void scheduleNext(Context context, int hour, int minute) {
        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;

        Intent i = new Intent(context, ReminderReceiver.class);
        PendingIntent pi = PendingIntent.getBroadcast(
                context, REQ_ALARM, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Calendar cal = Calendar.getInstance();
        cal.set(Calendar.HOUR_OF_DAY, hour);
        cal.set(Calendar.MINUTE, minute);
        cal.set(Calendar.SECOND, 0);
        cal.set(Calendar.MILLISECOND, 0);
        if (cal.getTimeInMillis() <= System.currentTimeMillis()) {
            cal.add(Calendar.DAY_OF_YEAR, 1);
        }

        am.setInexactRepeating(AlarmManager.RTC_WAKEUP, cal.getTimeInMillis(), AlarmManager.INTERVAL_DAY, pi);

        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putBoolean(KEY_ENABLED, true)
                .putInt(KEY_HOUR, hour)
                .putInt(KEY_MINUTE, minute)
                .putInt(KEY_IGNORED, 0)
                .apply();
    }

    public static void cancel(Context context) {
        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am != null) {
            Intent i = new Intent(context, ReminderReceiver.class);
            PendingIntent pi = PendingIntent.getBroadcast(
                    context, REQ_ALARM, i,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            am.cancel(pi);
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putBoolean(KEY_ENABLED, false)
                .apply();
    }

    private void showNotification(Context context) {
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "تذكير سؤال اليوم", NotificationManager.IMPORTANCE_DEFAULT);
            nm.createNotificationChannel(ch);
        }

        Intent open = new Intent(context, MainActivity.class);
        open.putExtra("open_tab", "play");
        open.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent contentIntent = PendingIntent.getActivity(
                context, 0, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        NotificationCompat.Builder b = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_launcher)
                .setContentTitle("سؤال اليوم في شوفلي حل جاهز!")
                .setContentText("حافظ على السلسلة متاعك وجاوب على تحدّي اليوم")
                .setAutoCancel(true)
                .setContentIntent(contentIntent);

        nm.notify(NOTIF_ID, b.build());
    }
}
