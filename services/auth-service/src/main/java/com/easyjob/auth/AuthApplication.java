package com.easyjob.auth;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.PropertySource;
import org.springframework.scheduling.annotation.EnableScheduling;
@SpringBootApplication
@EnableScheduling
@PropertySource("classpath:easyjob-nacos-defaults.properties")
public class AuthApplication {public static void main(String[] args){SpringApplication.run(AuthApplication.class,args);}}
