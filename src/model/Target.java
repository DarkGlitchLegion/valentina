package model;

import java.util.UUID;

public class Target {
    private UUID id;
    private String url;
    
    public Target() {
    
    }
    
    public Target(String url) {
        this.id = UUID.randomUUID();
        this.url = url;
    }

    public UUID getId() {
        return id;
    }

    public String getUrl() {
        return url;
    }

    public void setId(UUID id) {
        this.id = id;
    }

    public void setUrl(String url) {
        this.url = url;
    }
    
    
}
