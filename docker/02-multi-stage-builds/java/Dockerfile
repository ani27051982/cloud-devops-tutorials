# Multi-stage build of the Java orders service: Maven build, a jlink runtime, Spring Boot jar layers.
# Author: Animesh Kumar Dubey
#
# Build from the repository root:
#   docker build -f docker/02-multi-stage-builds/java/Dockerfile -t cdt-docker/orders-java:02 apps/orders/java

# ---- stage 1: build the jar and split it into layers ------------------------------------------
FROM maven:3.9.11-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
# The Maven repository lives in a cache mount: kept between builds, never in a layer.
RUN --mount=type=cache,target=/root/.m2 mvn -B -q dependency:go-offline
COPY src ./src
RUN --mount=type=cache,target=/root/.m2 mvn -B -q -DskipTests package \
 && java -Djarmode=tools -jar target/orders.jar extract --layers --launcher --destination /out

# ---- stage 2: a Java runtime with only the modules the service uses ---------------------------
# The list is `jdeps --print-module-deps` on the jar's classes and libraries (see the README).
FROM maven:3.9.11-eclipse-temurin-21 AS jre
RUN jlink --add-modules java.base,java.compiler,java.desktop,java.instrument,java.management,java.naming,java.net.http,java.prefs,java.rmi,java.scripting,java.security.jgss,java.sql,jdk.jfr,jdk.unsupported \
          --strip-debug --no-man-pages --no-header-files --compress=zip-6 --output /jre

# ---- stage 3: glibc + the runtime + the layers, least to most often changed -------------------
# distroless/base: glibc, CA certificates, tzdata, nonroot user. The jlink runtime needs only glibc.
FROM gcr.io/distroless/base-debian12:nonroot AS runtime
COPY --from=jre /jre /opt/jre
WORKDIR /app
COPY --from=build /out/dependencies/ ./
COPY --from=build /out/spring-boot-loader/ ./
COPY --from=build /out/snapshot-dependencies/ ./
COPY --from=build /out/application/ ./
ARG VERSION=dev
ENV JAVA_HOME=/opt/jre APP_VERSION=${VERSION}
EXPOSE 8080
USER 65532:65532
ENTRYPOINT ["/opt/jre/bin/java", "-XX:MaxRAMPercentage=75", "-XX:+ExitOnOutOfMemoryError", "org.springframework.boot.loader.launch.JarLauncher"]
