FROM maven:3.9.9-eclipse-temurin-21 AS reactor-build
WORKDIR /build
COPY pom.xml ./
COPY auth-common ./auth-common
COPY search-index-common ./search-index-common
COPY service-discovery-common ./service-discovery-common
COPY services/blog-service/pom.xml services/blog-service/pom.xml
COPY services/gateway/pom.xml services/gateway/pom.xml
COPY services/auth-service/pom.xml services/auth-service/pom.xml
COPY services/excel-service/pom.xml services/excel-service/pom.xml
COPY services/media-service/pom.xml services/media-service/pom.xml
COPY services/search-index-service/pom.xml services/search-index-service/pom.xml

FROM reactor-build AS blog-build
COPY contracts ./contracts
COPY services/blog-service/src ./services/blog-service/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    cp services/blog-service/src/main/resources/application-example.yml services/blog-service/src/main/resources/application.yml \
    && mvn -B -pl services/blog-service -am -DskipTests package

FROM reactor-build AS gateway-build
COPY services/gateway/src ./services/gateway/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    mvn -B -pl services/gateway -am -DskipTests package

FROM reactor-build AS auth-build
COPY services/auth-service/src ./services/auth-service/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    mvn -B -pl services/auth-service -am -DskipTests package

FROM eclipse-temurin:21-jre-jammy AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/* && useradd -u 10001 -m app
WORKDIR /app
USER 10001

FROM runtime AS blog
COPY --from=blog-build /build/services/blog-service/target/easyjob-0.0.1-SNAPSHOT.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]

FROM runtime AS gateway
COPY --from=gateway-build /build/services/gateway/target/*.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]

FROM runtime AS auth
COPY --from=auth-build /build/services/auth-service/target/easyjob-auth-0.0.1-SNAPSHOT.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]

FROM reactor-build AS excel-build
COPY services/excel-service/src ./services/excel-service/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    mvn -B -pl services/excel-service -am -DskipTests package

FROM runtime AS excel
USER root
RUN install -d -o 10001 -g 10001 /app/exports
USER 10001
COPY --from=excel-build /build/services/excel-service/target/easyjob-excel-0.0.1-SNAPSHOT.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]

FROM reactor-build AS media-build
COPY services/media-service/src ./services/media-service/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    mvn -B -pl services/media-service -am -DskipTests package

FROM runtime AS media
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* \
    && install -d -o 10001 -g 10001 /data
USER 10001
COPY --from=media-build /build/services/media-service/target/easyjob-media-0.0.1-SNAPSHOT.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]

FROM reactor-build AS search-index-build
COPY services/search-index-service/src ./services/search-index-service/src
RUN --mount=type=cache,id=easyjob-maven,target=/root/.m2/repository,sharing=locked \
    mvn -B -pl services/search-index-service -am -DskipTests package

FROM runtime AS search-index
COPY --from=search-index-build /build/services/search-index-service/target/easyjob-search-index-0.0.1-SNAPSHOT.jar /app/app.jar
ENTRYPOINT ["java","-jar","/app/app.jar"]
