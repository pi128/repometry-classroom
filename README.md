# RepoMetry - GitHub Analyzer

GitHub Analyzer is a full-stack web application being developed as the SP-29 Senior Project for CS 4850 at Kennesaw State University.

The application will use the GitHub REST and GraphQL APIs to collect and visualize repository and development activity, including commits, pull requests, issues, contributors, and other project metrics.

## Project Status

**Current Phase:** Planning / Requirements

The team is currently defining the Phase 1 prototype scope, technical architecture, project schedule, and individual areas of responsibility.

## Phase 1 - Must Have

Phase 1 will contain the functionality required for a working prototype.

Initial planned functionality includes:

- GitHub repository/user input
- GitHub API integration
- Repository information retrieval
- Commit activity and metrics
- Pull request activity and metrics
- Issue activity and metrics
- Contributor information
- Repository language information
- Dashboard visualizations and summary metrics

The exact Phase 1 requirements will be finalized during the requirements phase of the SDLC.

## Phase 2 - Nice to Have

Possible stretch features include:

- Repository health scoring
- Actionable repository recommendations
- README and license analysis
- Contribution guideline analysis
- Commit message consistency analysis
- CI/testing configuration analysis
- Contribution distribution analysis
- Analysis history
- Additional dashboard visualizations

Phase 2 features will only be pursued after the Phase 1 prototype is complete.

## Planned Technology

The current proposed technology stack includes:

### Frontend
- React
- Vite
- Chart.js or Recharts

### Backend
- Python
- FastAPI

### APIs
- GitHub REST API
- GitHub GraphQL API

### Data Storage
- SQLite during early development
- PostgreSQL if persistent production storage is required

### Development Tools
- GitHub
- GitHub Issues
- GitHub Projects
- Visual Studio Code
- Postman
- pytest
- Jest

The technology stack may change as the team completes requirements and design work.

## Team

- Ramon Mandujano
- Mikkel Welch
- Jesus Orellanes
- James Widner

Individual technical responsibilities will be finalized after the team reviews member strengths, interests, and project requirements.

## Development Workflow

Development work will be tracked using GitHub Issues and the GitHub Project board.

Changes should generally follow this workflow:

1. Select or create an Issue.
2. Create a branch for the Issue.
3. Make and commit changes on that branch.
4. Open a Pull Request into `main`.
5. Review and test the changes.
6. Merge the Pull Request when ready.

Example branch names:

- `docs/requirements`
- `feature/github-api`
- `feature/backend-foundation`
- `feature/frontend-foundation`
- `feature/repository-analysis`
- `feature/dashboard`
- `test/test-suite`
- `fix/short-description`

## Security

API credentials, access tokens, OAuth secrets, passwords, and other sensitive configuration must never be committed to the repository.

Environment-specific secrets will be stored outside of source control.

## Course

**Kennesaw State University**  
**CS 4850-02 - Senior Project**  
**Fall 2026**  
**Project: SP-29 GitHub Analyzer**
