package com.easyjob.service;

import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.AdminStatisticsMapper;
import com.easyjob.mapper.ExcelReportSnapshotMapper;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.mybatis.spring.SqlSessionFactoryBean;
import org.mybatis.spring.SqlSessionTemplate;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDate;
import java.time.YearMonth;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

@EnabledIfEnvironmentVariable(named = "EASYJOB_EXCEL_TEST_MYSQL_SCHEMA", matches = "excel_acceptance_[a-z0-9]+")
class MonthlyStatisticsExportDatabaseTest {
    @Test
    void concurrentWorkersReuseTheCommittedSnapshotAndCheckItsOwner() throws Exception {
        String database = System.getenv("EASYJOB_EXCEL_TEST_MYSQL_SCHEMA");
        String port = System.getenv("EASYJOB_EXCEL_TEST_MYSQL_PORT");
        var dataSource = new DriverManagerDataSource("jdbc:mysql://127.0.0.1:" + port + "/" + database, "root", "");
        var tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));
        tx.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
        var jdbc = new JdbcTemplate(dataSource);
        var statistics = mock(AdminStatisticsService.class);
        var store = mock(AdminStatisticsMapper.class);
        var factory = new SqlSessionFactoryBean();
        factory.setDataSource(dataSource);
        factory.setMapperLocations(new ClassPathResource("mapper/ExcelReportSnapshotMapper.xml"));
        var snapshots = new SqlSessionTemplate(factory.getObject()).getMapper(ExcelReportSnapshotMapper.class);
        var service = new MonthlyStatisticsExport(statistics, store, snapshots, new ObjectMapper());
        var job = UUID.randomUUID();
        var from = LocalDate.of(2026, 10, 1);
        var to = LocalDate.of(2026, 10, 31);
        when(statistics.monthlyExportRange(YearMonth.from(from), "business"))
                .thenReturn(new AdminStatisticsService.DateRange(from, to));
        when(statistics.readDaily(from, to, "business"))
                .thenReturn(List.of(new AdminStatisticsService.Daily(from.toString(), 1, 2, 3000, 4)));
        var loading = new CountDownLatch(1);
        var otherWorker = new CountDownLatch(1);
        when(store.topArticles("business")).thenAnswer(call -> {
            loading.countDown();
            assertTrue(otherWorker.await(5, TimeUnit.SECONDS));
            return List.of(Map.of("title", "初始快照", "views", 20));
        });
        try (var pool = Executors.newFixedThreadPool(2)) {
            var first = pool.submit(() -> tx.execute(status -> service.dataset(job, 42, 2, from, to, "business", "topArticles")));
            assertTrue(loading.await(5, TimeUnit.SECONDS));
            var second = pool.submit(() -> {
                otherWorker.countDown();
                return tx.execute(status -> service.dataset(job, 42, 2, from, to, "business", "topArticles"));
            });
            assertEquals(first.get(8, TimeUnit.SECONDS), second.get(8, TimeUnit.SECONDS));
            assertEquals("初始快照", first.get().getFirst().get("title").asText());
            assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM blog_excel_report_snapshot WHERE job_no = ?",
                    Integer.class, job.toString()));

            assertEquals(403, assertThrows(BusinessException.class, () -> tx.execute(status ->
                    service.dataset(job, 43, 2, from, to, "business", "daily"))).getCode());
            assertEquals(403, assertThrows(BusinessException.class, () -> tx.execute(status ->
                    service.dataset(job, 42, 1, from, to, "business", "daily"))).getCode());
            tx.executeWithoutResult(status -> {
                jdbc.queryForObject("SELECT job_no FROM blog_excel_report_snapshot WHERE job_no = ? FOR UPDATE",
                        String.class, job.toString());
                var committedPage = pool.submit(() -> tx.execute(read -> service.dataset(job, 42, 2, from, to, "business", "daily")));
                assertEquals(1, assertDoesNotThrow(() -> committedPage.get(4, TimeUnit.SECONDS)).size());
            });
            verify(store, times(1)).topArticles("business");
        } finally {
            service.purge(job, 42);
        }
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM blog_excel_report_snapshot WHERE job_no = ?",
                Integer.class, job.toString()));
    }
}
