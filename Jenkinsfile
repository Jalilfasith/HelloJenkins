pipeline {

    agent any

    environment {
        COMPOSE_PROJECT_NAME = 'hellojenkins'
    }

    options {
        disableConcurrentBuilds()
    }

    stages {

        stage('Validate') {
            steps {
                sh 'docker compose config -q'
            }
        }

        stage('Build') {
            steps {
                sh 'docker compose build'
            }
        }

        stage('Test') {
            steps {
                sh '''
                    docker run --rm jalil-jenkins:local sh -ec '
                        nginx -t
                        test -s /usr/share/nginx/html/index.html
                        test -s /usr/share/nginx/html/jalil.png
                    '
                '''
            }
        }

        stage('Deploy') {
            steps {
                sh 'docker compose up -d --no-build --wait --wait-timeout 120'
            }
        }

        stage('Verify') {
            steps {
                sh 'docker compose ps'

                sh '''
                    curl -fsS http://127.0.0.1:8181/ -o deployed.html
                    cmp site/index.html deployed.html
                '''
            }
        }
    }
}
