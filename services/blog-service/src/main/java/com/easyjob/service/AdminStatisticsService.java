package com.easyjob.service;

import com.alibaba.excel.EasyExcel;
import com.easyjob.exception.BusinessException;
import org.springframework.beans.factory.annotation.Autowired;
import com.easyjob.mapper.AdminStatisticsMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import java.io.ByteArrayOutputStream;
import java.sql.Timestamp;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.*;
import com.alibaba.excel.ExcelWriter;
import com.easyjob.service.AdminStatisticsService.Daily;
import com.easyjob.service.AdminStatisticsService.Distribution;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Aggregates only: no user contacts, article body, or invented historical view counts. */
@Service
public class AdminStatisticsService {
    private final AdminStatisticsMapper store;
    private final AdminConsoleService admin;
    private final Clock clock;
    @Autowired public AdminStatisticsService(AdminStatisticsMapper store,AdminConsoleService admin){this(store,admin,Clock.system(ZoneId.of("Asia/Shanghai")));}
    AdminStatisticsService(AdminStatisticsMapper store,AdminConsoleService admin,Clock clock){this.store=store;this.admin=admin;this.clock=clock;}
    public record Daily(String date,long newUsers,long newArticles,long readingMillis,long readingUsers) {
        public double readingSeconds(){return readingMillis/1000.0;}
    }
    public record Distribution(String name,long count) {}
    public record DateRange(LocalDate from, LocalDate to) {}
    public record Report(int days,String from,String to,String generatedAt,List<Daily> daily,
                         List<Distribution> articles,List<Distribution> levels,long periodNewUsers,
                         long periodNewArticles,double periodReadingSeconds,long periodReadingUsers,String source) {}

    @Transactional(readOnly=true,isolation=Isolation.REPEATABLE_READ)
    public Report statistics(Long actor,int days) {
        return statistics(actor,days,"business");
    }
    @Transactional(readOnly=true,isolation=Isolation.REPEATABLE_READ)
    public Report statistics(Long actor,int days,String source) {
        DateRange range = exportRange(actor, days, source);
        LocalDate from = range.from();
        LocalDate to = range.to();
        List<Daily> daily = readDaily(from, to, source);
        long newUsers = daily.stream().mapToLong(Daily::newUsers).sum();
        long newArticles = daily.stream().mapToLong(Daily::newArticles).sum();
        long millis = daily.stream().mapToLong(Daily::readingMillis).sum();
        Long distinct=store.distinctReaders(java.sql.Date.valueOf(from),java.sql.Date.valueOf(to.plusDays(1)),source);
        List<Map<String, Object>> articleCounts=store.articleDistribution(source);
        Long unpublished=store.countUnpublished(source);
        ArrayList<Distribution> articles=new ArrayList<Distribution>();
        for(int state=0;state<=2;state++) {
            final int current=state;
            long count=articleCounts.stream().filter(r->value(r,"status")==current).mapToLong(r->value(r,"amount")).sum();
            if(state==0)count=unpublished==null?0:unpublished;
            articles.add(new Distribution(switch(state){case 0->"未公开";case 1->"已发布";default->"已下架";},count));
        }
        List<Map<String, Object>> levelRows=store.levelDistribution(source);
        List<Map<String, Object>> configured=store.configuredLevels();
        TreeMap<Long, Long> levelCounts=new TreeMap<Long,Long>();for(Map<String, Object> row:configured)levelCounts.put(value(row,"level"),0L);
        for(Map<String, Object> row:levelRows)levelCounts.put(value(row,"level"),value(row,"amount"));
        List<Distribution> levels=levelCounts.entrySet().stream().map(e->new Distribution("L"+e.getKey(),e.getValue())).toList();
        return new Report(days,from.toString(),to.toString(),ZonedDateTime.now(clock).toOffsetDateTime().toString(),List.copyOf(daily),List.copyOf(articles),levels,newUsers,newArticles,millis/1000.0,distinct==null?0:distinct,source);
    }

    public void requireExportPermission(Long actor) {
        admin.requirePermission(actor, "statistics.read");
    }

    public DateRange exportRange(Long actor, int days, String source) {
        requireExportPermission(actor);
        validateFilters(days, source);
        LocalDate to = LocalDate.now(clock);
        return new DateRange(to.minusDays(days - 1), to);
    }

    public DateRange monthlyExportRange(YearMonth month, String source) {
        validateSource(source);
        if (month.getYear() < 1000 || !month.isBefore(YearMonth.now(clock))) {
            throw new BusinessException(400, "运营月报仅支持已结束的月份");
        }
        return new DateRange(month.atDay(1), month.atEndOfMonth());
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public List<Daily> exportPage(Long actor, LocalDate from, LocalDate to, String source, int offset, int limit) {
        requireExportPermission(actor);
        long days = ChronoUnit.DAYS.between(from, to) + 1;
        validateFilters(days, source);
        if (offset < 0 || limit < 1 || limit > 50) {
            throw new BusinessException(400, "导出分页参数无效");
        }
        if (offset >= days) return List.of();
        LocalDate pageFrom = from.plusDays(offset);
        LocalDate pageTo = from.plusDays(Math.min(days, (long) offset + limit) - 1);
        return readDaily(pageFrom, pageTo, source);
    }

    private static void validateFilters(long days, String source) {
        validateSource(source);
        if (days != 7 && days != 30 && days != 90) {
            throw new BusinessException(400, "统计范围仅支持7、30或90天");
        }
    }

    private static void validateSource(String source) {
        if (source == null || !List.of("business", "evaluation", "all").contains(source)) {
            throw new BusinessException(400, "数据来源无效");
        }
    }

    List<Daily> readDaily(LocalDate from, LocalDate to, String source) {
        LocalDate endDay = to.plusDays(1);
        Timestamp start = Timestamp.valueOf(from.atStartOfDay());
        Timestamp end = Timestamp.valueOf(endDay.atStartOfDay());
        Map<String, Map<String, Object>> users = index(store.dailyUsers(start, end, source));
        Map<String, Map<String, Object>> publications = index(store.dailyPublications(start, end, source));
        Map<String, Map<String, Object>> reading = index(store.dailyReading(
                java.sql.Date.valueOf(from), java.sql.Date.valueOf(endDay), source));
        List<Daily> daily = new ArrayList<>();
        for (LocalDate date = from; !date.isAfter(to); date = date.plusDays(1)) {
            String day = date.toString();
            daily.add(new Daily(day, value(users.get(day), "amount"), value(publications.get(day), "amount"),
                    value(reading.get(day), "millis"), value(reading.get(day), "readers")));
        }
        return daily;
    }
    private static Map<String,Map<String,Object>> index(List<Map<String,Object>> rows){HashMap<String, Map<String, Object>> map=new HashMap<String,Map<String,Object>>();for(Map<String, Object> row:rows)map.put(row.get("day").toString(),row);return map;}
    private static long value(Map<String,Object> row,String name){return row==null || row.get(name)==null?0:((Number)row.get(name)).longValue();}

    /** Bounded report (<100 daily rows), completed before setting the download headers. */
    public byte[] workbook(Report report) {
        ByteArrayOutputStream output=new ByteArrayOutputStream();
        try(ExcelWriter writer=EasyExcel.write(output).autoCloseStream(false).build()) {
            List<List<Object>> summary=List.<List<Object>>of(
                List.of("起始日期",report.from(),"趋势含起始日与结束日"),List.of("结束日期",report.to(),"Asia/Shanghai"),
                List.of("生成时间",OffsetDateTime.parse(report.generatedAt()).atZoneSameInstant(ZoneId.of("Asia/Shanghai")).format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")),"北京时间；文章和等级分布为生成时的当前快照"),
                List.of("数据范围",sourceLabel(report.source()),"按独立数据来源字段筛选；与账号是否禁用无关"),
                List.of("新增用户",report.periodNewUsers(),"所选来源内，区间内注册的账号，含禁用账号"),
                List.of("首次发布文章",report.periodNewArticles(),"按首次发布时间统计；含目前下架的文章，不含已删除文章"),
                List.of("有效阅读秒数",report.periodReadingSeconds(),"历史每日计时之和；不受管理员成长时长校正影响"),
                List.of("有效阅读用户数",report.periodReadingUsers(),"区间内有有效阅读时长的去重用户，不是每日人数之和"),
                List.of("文章状态分布","当前快照","未公开、已发布、已下架互斥；排除删除文章"),
                List.of("阅读等级分布","当前快照","已获等级与现行时长门槛的较高者，含禁用账号"));
            writer.write(summary,sheet(0,"统计说明",List.of("指标","值","口径")));
            List<List<Object>> daily=report.daily().stream().map(r->List.<Object>of(r.date(),r.newUsers(),r.newArticles(),r.readingSeconds(),r.readingUsers())).toList();
            writer.write(daily,sheet(1,"每日趋势",List.of("日期","新增用户","首次发布文章","有效阅读秒数","有效阅读用户数")));
            writer.write(report.articles().stream().map(r->List.<Object>of(r.name(),r.count())).toList(),sheet(2,"文章状态",List.of("状态","文章数")));
            writer.write(report.levels().stream().map(r->List.<Object>of(r.name(),r.count())).toList(),sheet(3,"阅读等级",List.of("等级","用户数")));
        }
        return output.toByteArray();
    }
    private static com.alibaba.excel.write.metadata.WriteSheet sheet(int id,String name,List<String> headers) {
        return EasyExcel.writerSheet(id,name).head(headers.stream().map(List::of).toList())
                .registerWriteHandler(new com.alibaba.excel.write.style.column.LongestMatchColumnWidthStyleStrategy()).build();
    }
    public static String sourceLabel(String source){return switch(source){case "business"->"真实业务";case "evaluation"->"评测样例";default->"全部数据";};}
}
