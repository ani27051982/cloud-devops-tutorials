# The Java orders image on distroless/java21: no shell, nonroot, and the full JRE instead of a jlink one.
# Author: Animesh Kumar Dubey
#
# Compare with ../../02-multi-stage-builds/java/Dockerfile (jlink): same app, about twice the size.
#   docker build -f docker/03-minimal-nonroot-images/java/Dockerfile -t cdt-docker/orders-java:03 apps/orders/java
FROM maven:3.9.11-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
RUN --mount=type=cache,target=/root/.m2 mvn -B -q dependency:go-offline
COPY src ./src
RUN --mount=type=cache,target=/root/.m2 mvn -B -q -DskipTests package \
 && java -Djarmode=tools -jar target/orders.jar extract --layers --launcher --destination /out

# distroless/java21: glibc, a full Java 21 runtime, CA certificates, user nonroot (65532). No shell.
FROM gcr.io/distroless/java21-debian12:nonroot AS runtime
WORKDIR /app
COPY --from=build /out/dependencies/ ./
COPY --from=build /out/spring-boot-loader/ ./
COPY --from=build /out/snapshot-dependencies/ ./
COPY --from=build /out/application/ ./
ARG VERSION=dev
ENV APP_VERSION=${VERSION}
EXPOSE 8080
USER 65532:65532
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75", "-XX:+ExitOnOutOfMemoryError", "org.springframework.boot.loader.launch.JarLauncher"]
